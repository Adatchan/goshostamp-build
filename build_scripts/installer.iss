; Inno Setup スクリプト (Inno Setup 6 でコンパイル)
[Setup]
AppName=号証スタンプ
AppVersion=1.0.0
DefaultDirName={autopf}\GoshoStamp
DefaultGroupName=号証スタンプ
OutputBaseFilename=GoshoStampSetup
Compression=lzma2
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
DisableProgramGroupPage=yes

[Languages]
Name: "japanese"; MessagesFile: "compiler:Languages\Japanese.isl"

[Files]
Source: "..\dist\GoshoStamp.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\号証スタンプ"; Filename: "{app}\GoshoStamp.exe"
Name: "{autodesktop}\号証スタンプ"; Filename: "{app}\GoshoStamp.exe"

[Run]
Filename: "{app}\GoshoStamp.exe"; Description: "号証スタンプを起動"; Flags: nowait postinstall skipifsilent
