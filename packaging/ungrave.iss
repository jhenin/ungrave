; Inno Setup script of the Windows installer: iscc /DVersion=X.Y.Z packaging\ungrave.iss
; (after pyinstaller packaging\ungrave.spec: installs dist\ungrave\ for the current user, no admin rights)
#ifndef Version
  #define Version "0.0.0"
#endif

[Setup]
AppId={{8C3B1E52-6A0D-4F0B-9D7E-5B2C1A9E4F31}
AppName=ungrave
AppVersion={#Version}
AppPublisher=Jérôme Hénin
AppPublisherURL=https://jhenin.github.io/ungrave/
AppSupportURL=https://github.com/jhenin/ungrave/issues
DefaultDirName={localappdata}\Programs\ungrave
DefaultGroupName=ungrave
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=ungrave-windows
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\ungrave.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ChangesAssociations=yes
LicenseFile=..\LICENSE

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\dist\ungrave\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\ungrave"; Filename: "{app}\ungrave.exe"
Name: "{autodesktop}\ungrave"; Filename: "{app}\ungrave.exe"; Tasks: desktopicon

[Registry]
; "Open with > ungrave" for PDFs (never the default PDF reader)
Root: HKCU; Subkey: "Software\Classes\Applications\ungrave.exe\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\ungrave.exe"" ""%1"""; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Applications\ungrave.exe\SupportedTypes"; ValueType: string; ValueName: ".pdf"; ValueData: ""
Root: HKCU; Subkey: "Software\Classes\.pdf\OpenWithProgids"; ValueType: string; ValueName: "ungrave.pdf"; ValueData: ""; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Classes\ungrave.pdf"; ValueType: string; ValueName: ""; ValueData: "PDF score (ungrave)"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\ungrave.pdf\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\ungrave.exe"" ""%1"""

[Run]
Filename: "{app}\ungrave.exe"; Description: "{cm:LaunchProgram,ungrave}"; Flags: nowait postinstall skipifsilent
