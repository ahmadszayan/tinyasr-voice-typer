cask "tinyasr-voice-typer" do
  version "1.0.0"
  sha256 "0000000000000000000000000000000000000000000000000000000000000000"

  url "https://github.com/ahmadszayan/tinyasr-voice-typer/releases/download/v#{version}/TinyASR_Voice_Typer_macOS.tar.gz"
  name "TinyASR Voice Typer"
  desc "100% offline floating voice-typing app powered by Telegram TinyASR (74 languages)"
  homepage "https://github.com/ahmadszayan/tinyasr-voice-typer"

  depends_on formula: "portaudio"

  binary "TinyASR_Voice_Typer/run_macos.sh", target: "tinyasr-voice-typer"

  caveats <<~EOS
    Grant Accessibility & Microphone permissions to your terminal or TinyASR
    in System Settings -> Privacy & Security so voice dictation can paste into any app.
    Run: tinyasr-voice-typer
  EOS
end
