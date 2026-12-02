; Inno Setup script for TikTok Content Manager.
; Built by packaging\build.ps1, which passes the version:  ISCC /DAppVersion=1.0.0 installer.iss
; Input:  dist\TikTokContentManager\  (PyInstaller output)
; Output: dist\TikTokContentManager-Setup-<version>.exe

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define AppName "TikTok Content Manager"
#define AppExe "TikTokContentManager.exe"
#define BuildDir AddBackslash(SourcePath) + "..\dist\TikTokContentManager"

[Setup]
; Never change AppId: Windows uses it to recognise upgrades and the uninstaller.
AppId={{6F1C2B7E-4D8A-4E39-9C5B-2A7E1F3D8B41}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppName}
VersionInfoVersion={#AppVersion}
; Installs for the current user by default (no administrator rights needed);
; the wizard offers "install for all users" when run by an administrator.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
SetupIconFile=..\assets\app.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
WizardStyle=modern
Compression=lzma2/ultra64
SolidCompression=yes
OutputDir=..\dist
OutputBaseFilename=TikTokContentManager-Setup-{#AppVersion}
; Ask to close the app if it is running during an upgrade or uninstall.
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; Remove the previous version's program files first, so no stale libraries remain.
; User data (%LOCALAPPDATA%\TikTokContentManager) and downloaded videos are not here.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#BuildDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[Messages]
; Shown on the last uninstall page.
UninstallStatusLabel=Removing %1. Your downloaded videos and library database are kept.
