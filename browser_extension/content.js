// TinyASR Companion Inline Pill for Google Docs, Gmail, and Notion
(function () {
  if (document.getElementById("tinyasr-inline-pill")) return;

  const pill = document.createElement("button");
  pill.id = "tinyasr-inline-pill";
  pill.type = "button";
  pill.textContent = "TinyASR (Alt+V)";
  Object.assign(pill.style, {
    position: "fixed",
    bottom: "18px",
    right: "18px",
    zIndex: "2147483647",
    background: "#26292F",
    color: "#EBEEF3",
    border: "1px solid #3C414A",
    borderRadius: "999px",
    padding: "7px 14px",
    fontSize: "12px",
    fontFamily: "Segoe UI, system-ui, sans-serif",
    cursor: "pointer",
    boxShadow: "0 4px 14px rgba(0,0,0,0.22)",
  });

  pill.addEventListener("click", async () => {
    try {
      const res = await fetch("http://127.0.0.1:18765/health");
      if (res.ok) {
        pill.textContent = "TinyASR Connected — Press Alt+V";
        setTimeout(() => (pill.textContent = "TinyASR (Alt+V)"), 2200);
      }
    } catch {
      pill.textContent = "Enable Local Bridge in TinyASR Settings";
      setTimeout(() => (pill.textContent = "TinyASR (Alt+V)"), 2600);
    }
  });

  document.body.appendChild(pill);
})();
