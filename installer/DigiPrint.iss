; DigiPrint installer (Inno Setup). Build one per role:
;   ISCC.exe /DRole=Host   DigiPrint.iss
;   ISCC.exe /DRole=Client DigiPrint.iss
; Optional: place console.json ({"url":"https://...","key":"..."}) in this folder to bake in the Creator Console address.
#ifndef Role
  #error Pass /DRole=Host or /DRole=Client
#endif
#define AppName "DigiPrint"
#ifndef AppVersion
  #define AppVersion "1.0.4"
#endif
#define Publisher "DigiSheba BD"
#define SiteUrl "https://www.digishebabd.com/"
#define ExeName "DigiPrint-" + Role + ".exe"
#define SrcDir "..\dist\DigiPrint-" + Role

[Setup]
#ifdef Signed
SignTool=dp
SignedUninstaller=yes
#endif
#if Role == "Host"
AppId={{6B1E4B52-7C3A-4F0E-9A57-1D3C8F2A0B11}
#else
AppId={{9D2F7A64-1B8E-4C35-B6A0-5E4D3C2B1A22}
#endif
AppName={#AppName} {#Role}
AppVersion={#AppVersion}
AppVerName={#AppName} {#Role} {#AppVersion}
AppPublisher={#Publisher}
AppPublisherURL={#SiteUrl}
AppSupportURL={#SiteUrl}
VersionInfoVersion={#AppVersion}
VersionInfoCompany={#Publisher}
VersionInfoDescription={#AppName} {#Role} Setup
DefaultDirName={autopf}\DigiSheba\{#AppName} {#Role}
DefaultGroupName={#AppName}
UninstallDisplayIcon={app}\{#ExeName}
UninstallDisplayName={#AppName} {#Role}
LicenseFile=..\LICENSE
InfoBeforeFile=PRIVACY_AND_SYSTEM_CHANGES.txt
SetupIconFile=assets\digiprint.ico
WizardImageFile=assets\wizard_side.bmp
WizardSmallImageFile=assets\wizard_small.bmp
OutputDir=output
OutputBaseFilename=DigiPrint-{#Role}-Setup-{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
CloseApplications=yes
RestartApplications=no
DisableProgramGroupPage=yes
WizardStyle=modern
ShowLanguageDialog=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"
#if Role == "Host"
Name: "hostautostart"; Description: "Start DigiPrint Host automatically when Windows starts (recommended, so other PCs can always print)"; GroupDescription: "Startup:"
#endif
Name: "telemetry"; Description: "Share basic usage information with DigiSheba BD to help improve DigiPrint (recommended). Never your documents or file names; see the privacy information shown before this page."; GroupDescription: "Privacy:"

[Registry]
#if Role == "Host"
Root: HKLM; Subkey: "SOFTWARE\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "DigiPrint-Host"; ValueData: """{app}\DigiPrint-Host.exe"" --tray"; Flags: uninsdeletevalue; Tasks: hostautostart
#else
Root: HKLM; Subkey: "SOFTWARE\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "DigiPrint-Client-Watcher"; ValueData: """{app}\DigiPrint-Client.exe"" --watch"; Flags: uninsdeletevalue
#endif

[Dirs]
Name: "{commonappdata}\DigiPrint"; Permissions: users-modify
#if Role == "Host"
Name: "{commonappdata}\DigiPrint\watch_spool"; Permissions: users-modify
#endif

[Files]
Source: "{#SrcDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "console.json"; DestDir: "{app}"; Flags: ignoreversion skipifsourcedoesntexist
Source: "THIRD_PARTY_NOTICES.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "PRIVACY_AND_SYSTEM_CHANGES.txt"; DestDir: "{app}"; DestName: "PRIVACY.txt"; Flags: ignoreversion
Source: "redist\MicrosoftEdgeWebview2Setup.exe"; DestDir: "{tmp}"; Flags: deleteafterinstall; Check: NeedsWebView2
#if Role == "Host"
; Bangla fonts are ADDED only when missing; existing fonts are never replaced and never removed on uninstall.
Source: "fonts\Kalpurush.ttf"; DestDir: "{autofonts}"; FontInstall: "Kalpurush"; Flags: onlyifdoesntexist uninsneveruninstall
Source: "fonts\NotoSansBengali.ttf"; DestDir: "{autofonts}"; FontInstall: "Noto Sans Bengali"; Flags: onlyifdoesntexist uninsneveruninstall
Source: "fonts\*.txt"; DestDir: "{app}\fonts"; Flags: ignoreversion
#endif

[Icons]
Name: "{autoprograms}\{#AppName}\{#AppName} {#Role}"; Filename: "{app}\{#ExeName}"
Name: "{autoprograms}\{#AppName}\Uninstall {#AppName} {#Role}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName} {#Role}"; Filename: "{app}\{#ExeName}"; Tasks: desktopicon

[Run]
#if Role == "Host"
; Open the Host's ports for the local network on EVERY Windows network type (Domain, Private and Public), local subnet only.
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""DigiPrint-Host"""; Flags: runhidden waituntilterminated; StatusMsg: "Configuring Windows Firewall..."
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""DigiPrint-Host-Discovery"""; Flags: runhidden waituntilterminated
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""DigiPrint-Host"" dir=in action=allow protocol=TCP localport=5050 profile=any remoteip=localsubnet enable=yes"; Flags: runhidden waituntilterminated
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""DigiPrint-Host-Discovery"" dir=in action=allow protocol=UDP localport=50500 profile=any remoteip=localsubnet enable=yes"; Flags: runhidden waituntilterminated
#endif
Filename: "{tmp}\MicrosoftEdgeWebview2Setup.exe"; Parameters: "/silent /install"; StatusMsg: "Installing Microsoft Edge WebView2 Runtime..."; Flags: waituntilterminated; Check: NeedsWebView2
; After an in-app silent update, start the app again automatically
#if Role == "Host"
Filename: "{app}\{#ExeName}"; Parameters: "--tray"; Flags: nowait runasoriginaluser; Check: IsUpdateRun
#else
Filename: "{app}\{#ExeName}"; Flags: nowait runasoriginaluser; Check: IsUpdateRun
#endif
#if Role == "Host"
Filename: "{app}\{#ExeName}"; Description: "Launch {#AppName} Host now"; Flags: nowait postinstall skipifsilent
#else
Filename: "{app}\{#ExeName}"; Parameters: "--setup"; Description: "Run {#AppName} Client setup now"; Flags: nowait postinstall skipifsilent
#endif

[Code]
function NeedsWebView2: Boolean;
var pv: String;
begin
  Result := True;
  if RegQueryStringValue(HKLM32, 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', pv) and (pv <> '') and (pv <> '0.0.0.0') then Result := False
  else if RegQueryStringValue(HKLM64, 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', pv) and (pv <> '') and (pv <> '0.0.0.0') then Result := False
  else if RegQueryStringValue(HKCU, 'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', pv) and (pv <> '') and (pv <> '0.0.0.0') then Result := False;
end;

function IsUpdateRun: Boolean;
begin
  Result := ExpandConstant('{param:UPDATE|0}') = '1';
end;

procedure CurStepChanged(CurStep: TSetupStep);
var v: String;
begin
  if (CurStep = ssPostInstall) and (not IsUpdateRun) then
  begin
    if WizardIsTaskSelected('telemetry') then v := 'true' else v := 'false';
    SaveStringToFile(ExpandConstant('{commonappdata}\DigiPrint\privacy.json'), '{"share_usage": ' + v + '}', False);
  end;
end;

[UninstallRun]
#if Role == "Host"
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""DigiPrint-Host"""; Flags: runhidden; RunOnceId: "DelFirewall"
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""DigiPrint-Host-Discovery"""; Flags: runhidden; RunOnceId: "DelFirewall2"
#endif
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM {#ExeName}"; Flags: runhidden; RunOnceId: "KillApp"

[Messages]
WelcomeLabel1=Welcome to {#AppName} {#Role} Setup
#if Role == "Host"
WelcomeLabel2=This installs the {#AppName} Host on this PC, the one connected to the printer.%n%nAfter setup you will create the admin login and the print queues from the Host panel.%n%nA product of DigiSheba BD. Built by Md Emran Hossain.
#else
WelcomeLabel2=This installs the {#AppName} Client on this PC so you can send documents to the office printer.%n%nAfter setup you will enter the Host PC address once.%n%nA product of DigiSheba BD. Built by Md Emran Hossain.
#endif
FinishedLabel=Setup has finished installing {#AppName} {#Role} on your computer.

