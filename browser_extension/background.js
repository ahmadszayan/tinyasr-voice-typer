// Talks to the TinyASR desktop app on this computer. Nothing is sent to the internet.
const api = globalThis.browser ?? chrome;
const BASE = "http://127.0.0.1:18765";

async function call(path, body) {
  const res = await fetch(BASE + path, body && {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || "failed");
  return data;
}

// Runs inside the page: with no argument it reads the selection, with text it replaces it.
function pageSelection(text) {
  const el = document.activeElement;
  const field = el && (el.tagName === "TEXTAREA" || (el.tagName === "INPUT" && el.selectionStart != null));
  const picked = field ? el.value.slice(el.selectionStart, el.selectionEnd) : String(getSelection());
  const editable = field ? !el.readOnly && !el.disabled : Boolean(el && el.isContentEditable);
  if (text == null) return { picked, editable };
  return editable && document.execCommand("insertText", false, text);
}

async function tidy(command, tabId) {
  const frames = await api.scripting.executeScript({ target: { tabId, allFrames: true }, func: pageSelection, args: [null] });
  const hit = frames.find((f) => f.result && f.result.picked.trim());
  if (!hit) return { status: "empty" };
  const { text } = await call("/format", { text: hit.result.picked, command });
  if (hit.result.editable) {
    const done = await api.scripting.executeScript({
      target: { tabId, frameIds: [hit.frameId] }, func: pageSelection, args: [text],
    });
    if (done[0]?.result) return { status: "replaced" };
  }
  return { status: "copy", text };
}

api.runtime.onMessage.addListener((msg, sender, reply) => {
  const jobs = {
    stats: () => call("/stats"),
    control: () => call("/control", { action: msg.action, value: msg.value || "" }),
    tidy: () => tidy(msg.command, msg.tabId),
  };
  if (!jobs[msg.type]) return false;
  jobs[msg.type]().then((data) => reply({ ok: true, data }), (e) => reply({ ok: false, error: String(e.message || e) }));
  return true;
});

const MENU = { trim: "Clean up spaces", bullets: "Make a bullet list", numbers: "Make a numbered list", lower: "lowercase", upper: "UPPERCASE", title: "Title Case" };
api.runtime.onInstalled.addListener(() => {
  api.contextMenus.removeAll(() => {
    api.contextMenus.create({ id: "root", title: "TinyASR: selected text", contexts: ["editable"] });
    for (const [id, title] of Object.entries(MENU)) {
      api.contextMenus.create({ id, parentId: "root", title, contexts: ["editable"] });
    }
  });
});
api.contextMenus.onClicked.addListener((info, tab) => {
  if (MENU[info.menuItemId] && tab) tidy(info.menuItemId, tab.id).catch(() => {});
});
