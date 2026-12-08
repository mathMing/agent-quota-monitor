#ifndef MyAppVersion
  #define MyAppVersion "1.0.0"
#endif
#ifndef MyArch
  #define MyArch "x64"
#endif

[Setup]
AppId={{8D7C4A22-91F2-4E2A-9B9A-6E1A4C5A7001}
AppName=Agent Quota Monitor
AppVersion={#MyAppVersion}
AppPublisher=Agent Quota Monitor
DefaultDirName={localappdata}\Programs\AgentQuotaMonitor
DefaultGroupName=Agent Quota Monitor
PrivilegesRequired=lowest
OutputDir=..\..\dist
OutputBaseFilename=AgentQuotaMonitor-Setup-{#MyArch}
SetupIconFile=..\..\assets\icon.ico
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\AgentQuotaMonitor.exe

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional icons:"
Name: "autostart"; Description: "Launch automatically at Windows sign-in (tray mode)"; GroupDescription: "Startup:"

[Files]
Source: "..\..\dist\AgentQuotaMonitor\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Agent Quota Monitor"; Filename: "{app}\AgentQuotaMonitor.exe"
Name: "{group}\Uninstall Agent Quota Monitor"; Filename: "{uninstallexe}"
Name: "{userdesktop}\Agent Quota Monitor"; Filename: "{app}\AgentQuotaMonitor.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "AgentQuotaMonitor"; ValueData: """{app}\AgentQuotaMonitor.exe"" --tray"; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\AgentQuotaMonitor.exe"; Description: "Launch Agent Quota Monitor"; Flags: nowait postinstall skipifsilent
