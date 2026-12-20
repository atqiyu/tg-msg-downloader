; Inno Setup 安装脚本：生成一键安装程序
; 通过 ISCC.exe /DAppVersion=0.5.0 /DSourceDir=... /DOutputDir=... /DProjectRoot=... 编译

#ifndef AppVersion
  #define AppVersion "0.5.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\..\dist\pyinstaller\tgmsg-web"
#endif
#ifndef OutputDir
  #define OutputDir "..\..\release"
#endif
#ifndef ProjectRoot
  #define ProjectRoot "..\.."
#endif
#ifndef ArchSuffix
  #define ArchSuffix "x64"
#endif
#ifndef ArchAllowed
  #define ArchAllowed "x64compatible"
#endif
#ifndef ArchInstall64
  #define ArchInstall64 "x64compatible"
#endif

[Setup]
AppId={{B6D7B4F1-7C7A-4D1E-9D1B-6C2D9A4E8F10}
AppName=TG Message Downloader
AppVersion={#AppVersion}
AppVerName=TG Message Downloader {#AppVersion}
AppPublisher=atqiyu
AppPublisherURL=https://github.com/atqiyu/tg-msg-downloader
AppSupportURL=https://github.com/atqiyu/tg-msg-downloader/issues
AppUpdatesURL=https://github.com/atqiyu/tg-msg-downloader/releases
DefaultDirName={localappdata}\Programs\tg-msg-downloader
DefaultGroupName=TG Message Downloader
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir={#OutputDir}
OutputBaseFilename=tg-msg-downloader-setup-{#AppVersion}-windows-{#ArchSuffix}
SetupIconFile={#ProjectRoot}\packaging\assets\icon.ico
UninstallDisplayIcon={app}\tgmsg-web.exe
UninstallDisplayName=TG Message Downloader
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed={#ArchAllowed}
ArchitecturesInstallIn64BitMode={#ArchInstall64}
VersionInfoVersion={#AppVersion}.0
VersionInfoProductName=TG Message Downloader
VersionInfoProductVersion={#AppVersion}
VersionInfoDescription=Telegram message downloader with local WebUI
DisableWelcomePage=no
CloseApplications=yes
RestartApplications=no

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: checkedonce

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\TG Message Downloader"; Filename: "{app}\tgmsg-web.exe"; WorkingDir: "{app}"; IconFilename: "{app}\tgmsg-web.exe"; Comment: "Telegram message downloader with local WebUI"
Name: "{autodesktop}\TG Message Downloader"; Filename: "{app}\tgmsg-web.exe"; WorkingDir: "{app}"; IconFilename: "{app}\tgmsg-web.exe"; Comment: "Telegram message downloader with local WebUI"; Tasks: desktopicon

[Run]
Filename: "{app}\tgmsg-web.exe"; Description: "Launch TG Message Downloader"; Flags: nowait postinstall skipifsilent
