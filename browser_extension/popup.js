async function checkBridge() {
  const el = document.getElementById("status");
  try {
    const res = await fetch("http://127.0.0.1:18765/health");
    if (res.ok) {
      el.textContent = "Connected to TinyASR Desktop App (Offline)";
      return;
    }
    el.textContent = "Local bridge responded with an error.";
  } catch {
    el.textContent = "Offline — Enable Local Bridge in TinyASR Settings.";
  }
}
document.getElementById("refresh").addEventListener("click", checkBridge);
checkBridge();
