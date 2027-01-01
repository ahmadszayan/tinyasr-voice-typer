const api = globalThis.browser ?? chrome;
const $ = (id) => document.getElementById(id);
const TEXT = {
  en: { on: "Connected", off: "App not found", rec: "Listening", start: "Start dictation", stop: "Stop", lang: "Language",
    tidy: "Selected text on this page", trim: "Clean spaces", bullets: "Bullet list", numbers: "Numbered list", title: "Title Case", upper: "UPPERCASE", lower: "lowercase",
    words: "words dictated", mins: "minutes saved", button: "Mic button on Docs, Gmail, Notion", retry: "Try again",
    help: "Open TinyASR on this computer. If it is already open, turn on “Connect the browser extension” in its Settings.",
    empty: "Select some text first.", replaced: "Done.", copied: "Copied. Paste it where you need it.", failed: "This page does not allow it." },
  bn: { on: "সংযুক্ত", off: "অ্যাপ পাওয়া যায়নি", rec: "শুনছি", start: "কথা শুরু করুন", stop: "থামান", lang: "ভাষা",
    tidy: "এই পেজে সিলেক্ট করা লেখা", trim: "স্পেস ঠিক করুন", bullets: "বুলেট লিস্ট", numbers: "নম্বর লিস্ট", title: "Title Case", upper: "UPPERCASE", lower: "lowercase",
    words: "শব্দ বলে লিখেছেন", mins: "মিনিট বেঁচেছে", button: "Docs, Gmail, Notion-এ মাইক বাটন", retry: "আবার দেখুন",
    help: "এই কম্পিউটারে TinyASR চালু করুন। চালু থাকলে তার সেটিংসে “ব্রাউজার এক্সটেনশনের সংযোগ” অন করুন।",
    empty: "আগে কিছু লেখা সিলেক্ট করুন।", replaced: "হয়ে গেছে।", copied: "কপি হয়েছে। যেখানে দরকার পেস্ট করুন।", failed: "এই পেজে এটা করা যায় না।" },
};
let t = TEXT.en, recording = false;
const ask = (msg) => api.runtime.sendMessage(msg).catch((e) => ({ ok: false, error: String(e) }));

function paint(s) {
  t = TEXT[s?.ui_language] || TEXT.en;
  document.documentElement.lang = s?.ui_language === "bn" ? "bn" : "en";
  document.querySelectorAll("[data-t]").forEach((el) => (el.textContent = t[el.dataset.t]));
  document.querySelectorAll("[data-cmd]").forEach((el) => (el.textContent = t[el.dataset.cmd]));
  $("help").textContent = t.help;
  $("retry").textContent = t.retry;
  $("online").hidden = !s;
  $("offline").hidden = Boolean(s);
  recording = Boolean(s?.recording);
  $("status").textContent = s ? (recording ? t.rec : t.on) : t.off;
  if (!s) return;
  $("mic").textContent = recording ? t.stop : `${t.start}  (${s.hotkey || "Alt+V"})`;
  $("mic").classList.toggle("rec", recording);
  $("lang").replaceChildren(...(s.languages || []).map((l) => new Option(l.name, l.code, false, l.code === s.language)));
  $("langrow").hidden = (s.languages || []).length < 2;
  $("words").textContent = Number(s.total_words || 0).toLocaleString();
  $("mins").textContent = Math.round(s.minutes_saved || 0);
}
async function refresh() {
  const r = await ask({ type: "stats" });
  paint(r?.ok ? r.data : null);
}

$("retry").onclick = refresh;
$("mic").onclick = async () => {
  const r = await ask({ type: "control", action: recording ? "stop" : "start" });
  // Closing the popup puts the cursor back in the page, where the words should go.
  if (r?.ok) window.close(); else refresh();
};
$("lang").onchange = async (e) => { await ask({ type: "control", action: "language", value: e.target.value }); setTimeout(refresh, 300); };
document.querySelectorAll("[data-cmd]").forEach((b) => (b.onclick = async () => {
  const [tab] = await api.tabs.query({ active: true, currentWindow: true });
  const r = await ask({ type: "tidy", command: b.dataset.cmd, tabId: tab?.id });
  let key = r?.ok ? r.data.status : "failed";
  if (key === "copy") key = await navigator.clipboard.writeText(r.data.text).then(() => "copied", () => "failed");
  $("note").textContent = t[key];
}));
api.storage.local.get("button").then((s) => ($("button").checked = s.button !== false));
$("button").onchange = (e) => api.storage.local.set({ button: e.target.checked });
refresh();
