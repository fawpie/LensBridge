; LensBridge Windows Setup Installer (Inno Setup 6)
; Bundles LensBridge.exe, Python/Qt/FFmpeg runtime, standalone ADB, Android APK,
; and installs/registers the native Windows 11 Virtual Camera COM DLL.

#define MyAppName "LensBridge"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "LensBridge"
#define MyAppURL "https://github.com/fawpie/LensBridge"
#define MyAppExeName "LensBridge.exe"

[Setup]
AppId={{8F4B91C2-5E1A-4D73-B906-2C8E4F1A37D5}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
LicenseFile=..\LICENSE
OutputDir=..\dist
OutputBaseFilename=LensBridge-Setup-v{#MyAppVersion}
SetupIconFile=..\assets\lensbridge.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
WizardStyle=modern
WizardImageFile=..\assets\wizard_banner.bmp
WizardSmallImageFile=..\assets\wizard_small.bmp
Compression=lzma2/max
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
CloseApplications=force
RestartApplications=no

[Languages]
Name: "turkish"; MessagesFile: "compiler:Languages\Turkish.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Dirs]
Name: "{commonappdata}\LensBridge"

[Files]
; Standalone PyInstaller application bundle (includes Python, PySide6, PyAV, OpenCV, ADB, APK, Assets)
Source: "..\build\pyinstaller\dist\LensBridge\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; Native Windows 11 Media Foundation Virtual Camera COM source DLL
Source: "..\pc\vcam_mf\LensBridgeMFSource.dll"; DestDir: "{commonappdata}\LensBridge"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\_internal\assets\lensbridge.ico"
Name: "{group}\{#MyAppName} Kaldır"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\_internal\assets\lensbridge.ico"; Tasks: desktopicon

[Run]
; Grant Users + LOCAL SERVICE permissions on C:\ProgramData\LensBridge for Windows Camera FrameServer
Filename: "{sys}\icacls.exe"; Parameters: """{commonappdata}\LensBridge"" /grant *S-1-5-32-545:(OI)(CI)M /grant *S-1-5-19:(OI)(CI)RX /T /Q"; Flags: runhidden waituntilterminated
; Register native Windows 11 Virtual Camera COM server
Filename: "{sys}\regsvr32.exe"; Parameters: "/s ""{commonappdata}\LensBridge\LensBridgeMFSource.dll"""; Flags: runhidden waituntilterminated
; Offer to launch LensBridge after installation
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM {#MyAppExeName}"; Flags: runhidden waituntilterminated; RunOnceId: "KillLensBridge"
Filename: "{sys}\regsvr32.exe"; Parameters: "/u /s ""{commonappdata}\LensBridge\LensBridgeMFSource.dll"""; Flags: runhidden waituntilterminated; RunOnceId: "UnregLensBridgeMF"

[UninstallDelete]
Type: files; Name: "{commonappdata}\LensBridge\frame.shm"
Type: dirifempty; Name: "{commonappdata}\LensBridge"
