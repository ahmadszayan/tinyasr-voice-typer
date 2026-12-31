//! Native TinyASR streaming helper with two modes:
//!
//! 1. Warm Daemon Mode (`tinyasr_helper --daemon`):
//!    Keeps the active `.tzf` model + Silero VAD resident in RAM so every dictation
//!    session starts in <1 ms with zero disk reload lag.
//!    JSON-lines protocol on stdin -> stdout:
//!      -> {"cmd":"load","model":"models/bn.tzf","vad":"models/silero_vad.onnx","lang":"bn"}
//!      <- {"type":"loaded","lang":"bn"}
//!      -> {"cmd":"start","lang":"bn"}
//!      <- {"type":"ready","lang":"bn"}
//!      -> {"cmd":"audio","pcm_b64":"..."}  (16 kHz mono signed 16-bit LE PCM)
//!      <- {"type":"partial","open":[...],"tail":[...]}
//!      <- {"type":"commit","words":[...]}
//!      -> {"cmd":"finish"}                 (flushes final words, keeps model warm)
//!      <- {"type":"done"}
//!      -> {"cmd":"cancel"}                 (drops session without flushing)
//!      -> {"cmd":"quit"}
//!
//! 2. One-Shot Streaming Mode (`tinyasr_helper --model ... --vad ... --lang bn`):
//!    Reads raw 16 kHz mono i16 LE PCM from stdin until EOF.

use serde::{Deserialize, Serialize};
use std::env;
use std::fs;
use std::io::{self, BufRead, Read, Write};
use tinyasr::{Event, Files, Models, Session};

#[derive(Serialize)]
struct WordJson {
    text: String,
    join: bool,
}

#[derive(Serialize)]
#[serde(tag = "type", rename_all = "lowercase")]
enum OutEvent {
    Loaded { lang: String },
    Ready { lang: String },
    Partial { open: Vec<WordJson>, tail: Vec<WordJson> },
    Commit { words: Vec<WordJson> },
    Replace { words: Vec<WordJson> },
    Done,
    Error { message: String },
}

#[derive(Deserialize)]
#[serde(tag = "cmd", rename_all = "lowercase")]
enum InCmd {
    Load { model: String, vad: String, lang: String },
    Start { lang: String },
    Audio { pcm_b64: String },
    Finish,
    Cancel,
    Quit,
}

fn emit(ev: &OutEvent) {
    if let Ok(line) = serde_json::to_string(ev) {
        let mut out = io::stdout().lock();
        let _ = writeln!(out, "{line}");
        let _ = out.flush();
    }
}

fn map_words(words: Vec<tinyasr::Word>) -> Vec<WordJson> {
    words
        .into_iter()
        .map(|w| WordJson {
            text: w.text,
            join: w.join,
        })
        .collect()
}

fn handle_event(ev: Event) {
    match ev {
        Event::Partial { open, tail } => emit(&OutEvent::Partial {
            open: map_words(open),
            tail: map_words(tail),
        }),
        Event::Commit(words) => emit(&OutEvent::Commit {
            words: map_words(words),
        }),
        Event::Replace(words) => emit(&OutEvent::Replace {
            words: map_words(words),
        }),
        _ => {}
    }
}

/// Zero-dependency RFC 4648 base64 decoder for PCM chunks in daemon mode.
fn decode_base64(input: &str) -> Result<Vec<u8>, &'static str> {
    fn val(b: u8) -> Option<u8> {
        match b {
            b'A'..=b'Z' => Some(b - b'A'),
            b'a'..=b'z' => Some(b - b'a' + 26),
            b'0'..=b'9' => Some(b - b'0' + 52),
            b'+' => Some(62),
            b'/' => Some(63),
            _ => None,
        }
    }
    let bytes: Vec<u8> = input
        .bytes()
        .filter(|b| !b.is_ascii_whitespace())
        .collect();
    if bytes.len() % 4 != 0 {
        return Err("Invalid base64 length");
    }
    let mut out = Vec::with_capacity((bytes.len() / 4) * 3);
    for chunk in bytes.chunks_exact(4) {
        let a = val(chunk[0]).ok_or("Invalid base64 char")?;
        let b = val(chunk[1]).ok_or("Invalid base64 char")?;
        out.push((a << 2) | (b >> 4));
        if chunk[2] != b'=' {
            let c = val(chunk[2]).ok_or("Invalid base64 char")?;
            out.push((b << 4) | (c >> 2));
            if chunk[3] != b'=' {
                let d = val(chunk[3]).ok_or("Invalid base64 char")?;
                out.push((c << 6) | d);
            }
        }
    }
    Ok(out)
}

fn load_models(model_path: &str, vad_path: &str) -> Result<Models, String> {
    let asr_bytes = fs::read(model_path).map_err(|e| format!("Failed to read {model_path}: {e}"))?;
    let vad_bytes = fs::read(vad_path).map_err(|e| format!("Failed to read {vad_path}: {e}"))?;
    Models::load(Files {
        asr: &asr_bytes,
        vad: &vad_bytes,
    })
    .map_err(|e| format!("Failed to load TinyASR models: {e:?}"))
}

fn run_daemon() {
    let stdin = io::stdin();
    let mut loaded_key: Option<(String, String)> = None;
    let mut models_opt: Option<Models> = None;
    let mut active_lang: String = "bn".into();
    let mut session_opt: Option<Session<'static>> = None;
    let mut samples: Vec<f32> = Vec::with_capacity(4096);

    for line_res in stdin.lock().lines() {
        let line = match line_res {
            Ok(l) => l,
            Err(_) => break,
        };
        let trimmed = line.trim();
        if trimmed.is_empty() {
            continue;
        }
        let cmd: InCmd = match serde_json::from_str(trimmed) {
            Ok(c) => c,
            Err(e) => {
                emit(&OutEvent::Error {
                    message: format!("Invalid command JSON: {e}"),
                });
                continue;
            }
        };

        match cmd {
            InCmd::Load { model, vad, lang } => {
                session_opt = None;
                active_lang = lang.clone();
                let key = (model.clone(), vad.clone());
                if loaded_key.as_ref() != Some(&key) {
                    // Drop previous models safely before loading new pack
                    models_opt = None;
                    match load_models(&model, &vad) {
                        Ok(m) => {
                            models_opt = Some(m);
                            loaded_key = Some(key);
                        }
                        Err(err) => {
                            loaded_key = None;
                            emit(&OutEvent::Error { message: err });
                            continue;
                        }
                    }
                }
                emit(&OutEvent::Loaded { lang });
            }
            InCmd::Start { lang } => {
                session_opt = None;
                active_lang = lang.clone();
                if let Some(ref m) = models_opt {
                    // SAFETY: `session_opt` is always dropped before `models_opt` is mutated or dropped.
                    let m_ref: &'static Models = unsafe { &*(m as *const Models) };
                    session_opt = Some(Session::new(m_ref, &[active_lang.as_str()], Default::default()));
                    emit(&OutEvent::Ready { lang });
                } else {
                    emit(&OutEvent::Error {
                        message: "No model loaded in daemon".into(),
                    });
                }
            }
            InCmd::Audio { pcm_b64 } => {
                if let Some(ref mut sess) = session_opt {
                    if let Ok(raw) = decode_base64(&pcm_b64) {
                        samples.clear();
                        for chunk in raw.chunks_exact(2) {
                            let s = i16::from_le_bytes([chunk[0], chunk[1]]);
                            samples.push(s as f32 / 32768.0);
                        }
                        if !samples.is_empty() {
                            for ev in sess.push(&samples) {
                                handle_event(ev);
                            }
                        }
                    }
                }
            }
            InCmd::Finish => {
                if let Some(mut sess) = session_opt.take() {
                    for ev in sess.finish() {
                        handle_event(ev);
                    }
                }
                emit(&OutEvent::Done);
            }
            InCmd::Cancel => {
                session_opt = None;
                emit(&OutEvent::Done);
            }
            InCmd::Quit => {
                session_opt = None;
                break;
            }
        }
    }
    session_opt = None;
    drop(models_opt);
}

fn parse_arg(args: &[String], flag: &str) -> Option<String> {
    let mut i = 0;
    while i + 1 < args.len() {
        if args[i] == flag {
            return Some(args[i + 1].clone());
        }
        i += 1;
    }
    None
}

fn main() {
    let args: Vec<String> = env::args().collect();
    if args.iter().any(|a| a == "--daemon") {
        run_daemon();
        return;
    }

    let model_path = match parse_arg(&args, "--model") {
        Some(p) => p,
        None => {
            emit(&OutEvent::Error {
                message: "Missing --model path (or pass --daemon)".into(),
            });
            std::process::exit(2);
        }
    };
    let vad_path = match parse_arg(&args, "--vad") {
        Some(p) => p,
        None => {
            emit(&OutEvent::Error {
                message: "Missing --vad path".into(),
            });
            std::process::exit(2);
        }
    };
    let lang = parse_arg(&args, "--lang").unwrap_or_else(|| "bn".into());

    let models = match load_models(&model_path, &vad_path) {
        Ok(m) => m,
        Err(message) => {
            emit(&OutEvent::Error { message });
            std::process::exit(1);
        }
    };

    let mut session = Session::new(&models, &[lang.as_str()], Default::default());
    emit(&OutEvent::Ready { lang });

    let mut stdin = io::stdin().lock();
    let mut buf = vec![0u8; 5120];
    let mut samples: Vec<f32> = Vec::with_capacity(2560);
    let mut carry: Option<u8> = None;

    loop {
        match stdin.read(&mut buf) {
            Ok(0) => break,
            Ok(n) => {
                samples.clear();
                let mut offset = 0usize;
                if let Some(prev) = carry.take() {
                    if n >= 1 {
                        let s = i16::from_le_bytes([prev, buf[0]]);
                        samples.push(s as f32 / 32768.0);
                        offset = 1;
                    }
                }
                let rem = &buf[offset..n];
                let mut chunks = rem.chunks_exact(2);
                for chunk in &mut chunks {
                    let s = i16::from_le_bytes([chunk[0], chunk[1]]);
                    samples.push(s as f32 / 32768.0);
                }
                if let Some(&leftover) = chunks.remainder().first() {
                    carry = Some(leftover);
                }
                if samples.is_empty() {
                    continue;
                }
                for ev in session.push(&samples) {
                    handle_event(ev);
                }
            }
            Err(_) => break,
        }
    }

    for ev in session.finish() {
        handle_event(ev);
    }
}
