# Code Signing Policy (SignPath Foundation — Free Open-Source Signing)

Free code signing for official Windows releases of **TinyASR Voice Typer** is provided by
[SignPath.io](https://signpath.io/), with certificates provided by the
[SignPath Foundation](https://signpath.org/).

## Committers & Reviewers
- All signed binaries are built exclusively from tagged commits (`v*.*.*`) in this
  public GitHub repository via `.github/workflows/release.yml` (GitHub-hosted `windows-latest` runners).
- No locally compiled developer binaries are ever submitted for signing.

## Privacy & Security Commitment
- TinyASR Voice Typer is **100% offline** and sends **zero telemetry**, analytics, or audio
  to any remote server.
- Model files are downloaded directly from Hugging Face (`TelegramMessenger/TinyASR`) with
  SHA-256 verification.

## Enabling SignPath in Your Fork / Repository
1. Apply for a free open-source account at https://signpath.org/
2. Create a Signing Policy and Project (`tinyasr-voice-typer`) linked to this GitHub repo.
3. Add two GitHub Repository Secrets:
   - `SIGNPATH_ORGANIZATION_ID`
   - `SIGNPATH_API_TOKEN`
4. Push a release tag (`git tag v1.0.0 && git push --tags`) — `.github/workflows/release.yml`
   will automatically sign `TinyASR_Voice_Typer.exe` and `TinyASR_Voice_Typer_Setup.exe` so
   Windows SmartScreen trusts your release cleanly.
