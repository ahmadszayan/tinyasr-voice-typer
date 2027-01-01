// Small mic button on Google Docs, Gmail and Notion. Click to start or stop TinyASR.
(function () {
  const api = globalThis.browser ?? chrome;
  if (window.top !== window || document.getElementById("tinyasr-mic")) return;

  const host = document.createElement("div");
  host.id = "tinyasr-mic";
  const root = host.attachShadow({ mode: "closed" });
  root.innerHTML = `
    <style>
      :host { position: fixed; right: 20px; bottom: 84px; z-index: 2147483647; }
      button { all: unset; box-sizing: border-box; display: flex; align-items: center; gap: 8px; height: 40px; padding: 5px;
        border-radius: 20px; background: #1E2128; border: 1px solid #353B48; color: #F1F3F6; cursor: pointer;
        font: 600 13px "Segoe UI", system-ui, sans-serif; box-shadow: 0 6px 18px rgba(0,0,0,.24); }
      button:focus-visible { outline: 2px solid #7FA0DC; outline-offset: 2px; }
      i { display: grid; place-items: center; width: 28px; height: 28px; border-radius: 50%; background: #4A73C4; }
      .rec i { background: #D96B52; }
      .mic, .rec .stop { display: block; } .stop, .rec .mic { display: none; }
      span:not(:empty) { padding-right: 10px; }
    </style>
    <button type="button" aria-label="Start or stop TinyASR voice typing">
      <i><svg class="mic" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2.2" stroke-linecap="round"><rect x="9" y="3" width="6" height="11" rx="3" fill="#fff" stroke="none"/><path d="M6 11a6 6 0 0 0 12 0M12 17v4"/></svg>
      <svg class="stop" width="12" height="12" viewBox="0 0 12 12"><rect width="12" height="12" rx="2.5" fill="#fff"/></svg></i><span role="status"></span>
    </button>`;
  const btn = root.querySelector("button");
  const label = root.querySelector("span");
  let recording = false, timer = 0, noteTimer = 0;

  const ask = (msg) => api.runtime.sendMessage(msg).catch(() => ({ ok: false }));
  function show(on) {
    recording = on;
    btn.classList.toggle("rec", on);
    clearTimeout(noteTimer);
    label.textContent = on ? "Listening" : "";
  }
  function note(text) {
    show(false);
    label.textContent = text;
    noteTimer = setTimeout(() => (label.textContent = ""), 3500);
  }
  // Only watches the app while a dictation is running.
  function watch() {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const r = await ask({ type: "stats" });
      show(Boolean(r?.ok && r.data.recording));
      if (recording) watch();
    }, 1000);
  }

  btn.addEventListener("mousedown", (e) => e.preventDefault()); // keep the cursor in the document
  btn.addEventListener("click", async () => {
    const r = await ask({ type: "control", action: recording ? "stop" : "start" });
    if (!r?.ok) return note("Open TinyASR first");
    show(!recording);
    watch();
  });

  const place = (on) => (on === false ? host.remove() : document.body.appendChild(host));
  api.storage.local.get("button").then((s) => place(s.button));
  api.storage.onChanged.addListener((c) => c.button && place(c.button.newValue));
})();
