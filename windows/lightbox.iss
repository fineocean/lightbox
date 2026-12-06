; Inno Setup script for the Windows installer. Run after windows/build.sh:
;   set LIGHTBOX_VERSION=0.1.0 && iscc windows\lightbox.iss
; Output: dist\Lightbox-Setup-<version>.exe

#define AppVersion GetEnv("LIGHTBOX_VERSION")

[Setup]
; Never change AppId: Windows uses it to match updates to the installed app.
AppId={{B8A2F9BC-41C9-46FF-AB4B-326625CC56C1}
AppName=Lightbox
AppVersion={#AppVersion}
AppPublisher=FineOcean
AppPublisherURL=https://github.com/fineocean/lightbox
AppSupportURL=https://github.com/fineocean/lightbox/issues
DefaultDirName={autopf}\Lightbox
DefaultGroupName=Lightbox
DisableProgramGroupPage=yes
LicenseFile=..\LICENSE
OutputDir=..\dist
OutputBaseFilename=Lightbox-Setup-{#AppVersion}
SetupIconFile=..\build\icon\lightbox.ico
UninstallDisplayIcon={app}\Lightbox.exe
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequiredOverridesAllowed=dialog
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[Files]
Source: "..\dist\Lightbox\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\Lightbox"; Filename: "{app}\Lightbox.exe"
Name: "{autodesktop}\Lightbox"; Filename: "{app}\Lightbox.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Lightbox.exe"; Description: "{cm:LaunchProgram,Lightbox}"; Flags: nowait postinstall skipifsilent
