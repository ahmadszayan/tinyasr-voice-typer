; Inno Setup Script for TinyASR Voice Typer (Windows 10 / 11 x64)
; Produces TinyASR_Voice_Typer_Setup.exe (No Admin Required — Per-User Install)

#define MyAppName "TinyASR Voice Typer"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "TinyASR Voice Typer Contributors"
#define MyAppURL "https://github.com/ahmadszayan/tinyasr-voice-typer"
#define MyAppExeName "TinyASR_Voice_Typer.exe"

[Setup]
AppId={{8D6B2A1E-9F4C-4B28-B7E1-9E4F5A6B7C8D}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}/issues
DefaultDirName={localappdata}\Programs\TinyASRVoiceTyper
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\..\dist_installer
OutputBaseFilename=TinyASR_Voice_Typer_Setup
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
LicenseFile=..\..\LICENSE

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "startmenuicon"; Description: "Create a Start Menu shortcut"; GroupDescription: "Shortcuts:"
Name: "desktopicon"; Description: "Create a Desktop shortcut icon"; GroupDescription: "Shortcuts:"; Flags: unchecked
Name: "autostart"; Description: "Launch silently at Windows startup (system tray)"; GroupDescription: "Startup:"; Flags: unchecked

[Files]
Source: "..\..\dist\TinyASR_Voice_Typer\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: startmenuicon
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "TinyASRVoiceTyper"; ValueData: """{app}\{#MyAppExeName}"" --minimized"; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
