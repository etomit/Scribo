; Installateur de Scribo (Inno Setup 6.6+) : « Scribo-Setup-vX.Y.Z.exe ».
;
; Fabriqué par tools/publier_version.py ; à la main :
;   ISCC.exe /DAppVersion=1.2.0 /DSrcDir=<contenu de la version> /DOutDir=dist installer\scribo.iss
; SrcDir = le contenu publié (git archive + scribo_manifest.json), le même que le zip des mises à jour.
;
; Déroulé : accueil -> dossier -> vérification du PC -> copie du programme (quelques Mo) -> install.ps1
; (Python, PyTorch, modèles d'IA : 20 à 60 min) avec la progression dans l'assistant -> « Lancer Scribo ».
; Désinstallation : Paramètres > Applications ; elle demande s'il faut aussi supprimer les réunions.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef SrcDir
  #define SrcDir "..\dist\src"
#endif
#ifndef OutDir
  #define OutDir "..\dist"
#endif
; Nom du verrou posé par Scribo ouvert (APP_MUTEX dans rpma/ui/server.py) ; modifiable pour les tests
#ifndef AppMutexName
  #define AppMutexName "ScriboAppMutex"
#endif

; Configuration requise : mêmes valeurs que rpma/sysreq.py (tests/test_sysreq.py vérifie qu'elles concordent)
#define MinVram 8
#define RecoVram 12
#define MinRam 16
#define RecoRam 32
#define MinCoeurs 6
#define RecoCoeurs 8
#define MinDisque 35
#define RecoDisque 50
#define MinCuda100 1206

; Même identifiant que UNINSTALL_KEY dans rpma/updater.py (version affichée dans « Applications »)
#define AppIdGuid "5B98FE31-6F63-47E5-9064-9B9205BC6385"

[Setup]
AppId={{{#AppIdGuid}}
AppName=Scribo
AppVersion={#AppVersion}
AppVerName=Scribo {#AppVersion}
AppPublisher=Scribo
AppPublisherURL=https://github.com/etomit/Scribo
AppSupportURL=https://github.com/etomit/Scribo/issues
AppUpdatesURL=https://github.com/etomit/Scribo/releases
AppComments=Greffier de réunions, 100 % local
VersionInfoVersion={#AppVersion}
VersionInfoDescription=Installation de Scribo
; Signature (si un certificat est configuré, voir docs/SIGNATURE.md) : installateur et désinstallateur signés
#ifdef Signer
SignTool=scribosign
SignedUninstaller=yes
#endif
; Installation pour l'utilisateur, sans droits administrateur : Scribo écrit dans son propre dossier
; (réunions, modèles, mises à jour automatiques), ce que « Program Files » interdirait.
PrivilegesRequired=lowest
UsedUserAreasWarning=no
; RedirectionGuard (actif par défaut depuis Inno Setup 6.7) se retrouve aussi dans install.ps1 : uv ne peut
; alors plus créer ni traverser sa jonction « cpython-3.12-… » (erreur 448, mesuré). Cette protection
; vise les installateurs administrateur (élévation de privilèges) ; celui-ci tourne sans droits admin.
RedirectionGuard=no
DefaultDirName={sd}\Scribo
UsePreviousAppDir=yes
DisableProgramGroupPage=yes
DisableWelcomePage=no
DisableReadyPage=no
DisableDirPage=no
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; Windows 10 2004 (build 19041) : capture du son par processus
MinVersion=10.0.19041
; Python, PyTorch et modèles téléchargés ensuite par install.ps1 (mesuré : ~24 Go)
ExtraDiskSpaceRequired=25_000_000_000
AppMutex={#AppMutexName}
SetupMutex=ScriboSetupMutex
CloseApplications=no
OutputDir={#OutDir}
OutputBaseFilename=Scribo-Setup-v{#AppVersion}
SetupIconFile=..\rpma\ui\static\rpma.ico
UninstallDisplayIcon={app}\rpma\ui\static\rpma.ico
UninstallDisplayName=Scribo
WizardStyle=modern dark polar includetitlebar
WizardImageFile=assistant.png
WizardSmallImageFile=assistant_petit.png
Compression=lzma2/max
SolidCompression=yes
ShowLanguageDialog=no

[Languages]
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[Messages]
fr.WelcomeLabel1=Bienvenue dans l'installation de Scribo
fr.WelcomeLabel2=Scribo enregistre vos réunions, les transcrit et en rédige le compte rendu, sur votre PC.%n%nL'installation télécharge environ 20 Go (Python, modèles d'IA) : comptez 20 à 60 minutes.%n%nIl faut une carte graphique NVIDIA.
fr.FinishedHeadingLabel=Scribo est installé
fr.FinishedLabelNoIcons=Scribo est prêt. Il se met à jour tout seul.%n%nPrévenez toujours les participants qu'ils sont enregistrés.
fr.FinishedLabel=Scribo est prêt (raccourci « Scribo »). Il se met à jour tout seul.%n%nPrévenez toujours les participants qu'ils sont enregistrés.

[Tasks]
Name: "bureau"; Description: "Créer un raccourci sur le Bureau"

[Files]
Source: "verifier_pc.ps1"; Flags: dontcopy
; Programme (vos fichiers personnels sont traités à part : jamais écrasés)
Source: "{#SrcDir}\*"; DestDir: "{app}"; Excludes: "\config.yaml,\knowledge\agents.yaml,\knowledge\lexique.yaml"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "{#SrcDir}\config.yaml"; DestDir: "{app}"; Flags: onlyifdoesntexist uninsneveruninstall
Source: "{#SrcDir}\knowledge\agents.yaml"; DestDir: "{app}\knowledge"; Flags: onlyifdoesntexist uninsneveruninstall
Source: "{#SrcDir}\knowledge\lexique.yaml"; DestDir: "{app}\knowledge"; Flags: onlyifdoesntexist uninsneveruninstall

[Dirs]
Name: "{app}\reunions"; Flags: uninsneveruninstall
Name: "{app}\knowledge\docs"; Flags: uninsneveruninstall

[Icons]
; AppUserModelID identique à celui de la fenêtre (rpma/ui/server.py) : l'épinglage à la barre des tâches fonctionne
Name: "{autoprograms}\Scribo"; Filename: "{app}\.venv\Scripts\pythonw.exe"; Parameters: "-m rpma.bureau"; WorkingDir: "{app}"; IconFilename: "{app}\rpma\ui\static\rpma.ico"; Comment: "Scribo (comptes rendus de réunions, 100 % local)"; AppUserModelID: "Scribo.Interface"
Name: "{autodesktop}\Scribo"; Filename: "{app}\.venv\Scripts\pythonw.exe"; Parameters: "-m rpma.bureau"; WorkingDir: "{app}"; IconFilename: "{app}\rpma\ui\static\rpma.ico"; Comment: "Scribo (comptes rendus de réunions, 100 % local)"; AppUserModelID: "Scribo.Interface"; Tasks: bureau

[Run]
Filename: "{app}\.venv\Scripts\pythonw.exe"; Parameters: "-m rpma.bureau"; WorkingDir: "{app}"; Description: "Lancer Scribo"; Flags: postinstall nowait skipifsilent skipifdoesntexist; Check: ComposantsOk

[Code]
const
  NIV_INCOMPATIBLE = 0;
  NIV_INSUFFISANTE = 1;
  NIV_MINIMUM = 2;
  NIV_RECOMMANDEE = 3;

var
  PcPage: TWizardPage;
  VerdictLabel: TNewStaticText;
  ForceBox: TNewCheckBox;
  PcDetecte: Boolean;
  PcRam10, PcCoeurs, PcVram10, PcCuda100: Integer;
  PcGpu: String;
  Niveau: Integer;
  { installation des composants (install.ps1) }
  EtapeDebut, EtapeFin, Avance: Integer;
  DerniereLigne: String;
  EchecComposants: Boolean;
  { désinstallation }
  SupprimerDonnees: Boolean;

{ ------------------------------------------------------------------ utilitaires }
function Dixiemes(V: Integer): String;
begin
  Result := Format('%d,%d', [V div 10, V mod 10]);
  if V mod 10 = 0 then Result := IntToStr(V div 10);
end;

{ 2 = recommandé, 1 = minimum, 0 = insuffisant, -1 = inconnu. Valeurs en dixièmes, tolérance 6 %
  (une barrette de 16 Go est vue comme ~15,8 Go), comme rpma/sysreq.py }
function Note(V10, MinV, RecoV: Integer): Integer;
begin
  if V10 < 0 then Result := -1
  else if V10 * 100 >= RecoV * 940 then Result := 2
  else if V10 * 100 >= MinV * 940 then Result := 1
  else Result := 0;
end;

function ValeurDe(const Ligne, Cle: String): String;
begin
  Result := '';
  if Pos(Cle + '=', Ligne) = 1 then Result := Trim(Copy(Ligne, Length(Cle) + 2, MaxInt));
end;

procedure DetecterPc;
var
  Sortie: TExecOutput;
  Code, I: Integer;
  L, V: String;
begin
  PcRam10 := -1; PcCoeurs := -1; PcVram10 := -1; PcCuda100 := -1; PcGpu := '';
  ExtractTemporaryFile('verifier_pc.ps1');
  try
    if ExecAndCaptureOutput(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
         '-NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{tmp}\verifier_pc.ps1') + '"',
         '', SW_HIDE, ewWaitUntilTerminated, Code, Sortie) then
      for I := 0 to GetArrayLength(Sortie.StdOut) - 1 do
      begin
        L := Sortie.StdOut[I];
        Log('PC : ' + L);
        V := ValeurDe(L, 'ram10'); if V <> '' then PcRam10 := StrToIntDef(V, -1);
        V := ValeurDe(L, 'coeurs'); if V <> '' then PcCoeurs := StrToIntDef(V, -1);
        V := ValeurDe(L, 'vram10'); if V <> '' then PcVram10 := StrToIntDef(V, -1);
        V := ValeurDe(L, 'cuda100'); if V <> '' then PcCuda100 := StrToIntDef(V, -1);
        V := ValeurDe(L, 'gpu'); if V <> '' then PcGpu := V;
      end;
  except
    Log('Détection du PC impossible : ' + GetExceptionMessage);
  end;
  PcDetecte := True;
end;

function DisqueLibre10: Integer;
var
  Libre, Total: Int64;
begin
  Result := -1;
  if GetSpaceOnDisk64(ExtractFileDrive(WizardDirValue) + '\', Libre, Total) then
    Result := Libre div 107374182;   { 1 Go / 10 }
end;

{ ------------------------------------------------------------------ page « Vérification du PC » }
function NouveauTexte(X, Y, W: Integer; const S: String; Gras: Boolean): TNewStaticText;
begin
  Result := TNewStaticText.Create(PcPage);
  Result.Parent := PcPage.Surface;
  Result.Left := X; Result.Top := Y;
  Result.AutoSize := False; Result.Width := W;
  Result.Caption := S;
  if Gras then Result.Font.Style := [fsBold];
end;

{ Ligne I du tableau (4 colonnes) ; N = note de la colonne « Votre PC » }
procedure Ligne(I: Integer; const Critere, Mini, Reco, Valeur: String; N: Integer);
var
  Y: Integer;
begin
  Y := ScaleY(24 + I * 22);
  NouveauTexte(0, Y, ScaleX(145), Critere, False);
  NouveauTexte(ScaleX(150), Y, ScaleX(70), Mini, False);
  NouveauTexte(ScaleX(225), Y, ScaleX(85), Reco, False);
  { le thème sombre impose la couleur du texte : ce qui n'est pas « recommandé » est en gras }
  NouveauTexte(ScaleX(315), Y, PcPage.SurfaceWidth - ScaleX(315), Valeur, N <> 2);
end;

function Marque(N: Integer): String;
begin
  case N of
    2: Result := '  ✔';
    1: Result := '  juste';
  else
    Result := '  ✖ insuffisant';
  end;
end;

{ abaisse le niveau global selon la note d'un critère (0 = insuffisant, 1 = minimum) }
procedure Abaisser(N: Integer);
begin
  if (N = 0) and (Niveau > NIV_INSUFFISANTE) then Niveau := NIV_INSUFFISANTE;
  if (N = 1) and (Niveau > NIV_MINIMUM) then Niveau := NIV_MINIMUM;
end;

procedure RemplirPagePc;
var
  I, N, Disque10: Integer;
  Txt: String;
begin
  { vide la page (si on revient en arrière après avoir changé de dossier) }
  for I := PcPage.Surface.ControlCount - 1 downto 0 do
    PcPage.Surface.Controls[I].Free;
  NouveauTexte(0, 0, ScaleX(145), 'Critère', True);
  NouveauTexte(ScaleX(150), 0, ScaleX(70), 'Minimum', True);
  NouveauTexte(ScaleX(225), 0, ScaleX(85), 'Recommandé', True);
  NouveauTexte(ScaleX(315), 0, ScaleX(100), 'Votre PC', True);

  Niveau := NIV_RECOMMANDEE;
  if PcGpu = '' then
  begin
    Ligne(0, 'Carte graphique', 'NVIDIA', 'RTX 30/40/50', 'aucune NVIDIA  ✖', 0);
    Niveau := NIV_INCOMPATIBLE;
  end else
    Ligne(0, 'Carte graphique', 'NVIDIA', 'RTX 30/40/50', PcGpu, 2);

  if PcGpu = '' then
    Ligne(1, 'Pilote NVIDIA', 'CUDA 12.6', 'récent', '—', 0)
  else if (PcCuda100 >= 0) and (PcCuda100 < {#MinCuda100}) then
  begin
    Ligne(1, 'Pilote NVIDIA', 'CUDA 12.6', 'récent', Format('CUDA %d.%d  ✖ trop ancien', [PcCuda100 div 100, PcCuda100 mod 100]), 0);
    Niveau := NIV_INCOMPATIBLE;
  end else if PcCuda100 >= 0 then
    Ligne(1, 'Pilote NVIDIA', 'CUDA 12.6', 'récent', Format('CUDA %d.%d  ✔', [PcCuda100 div 100, PcCuda100 mod 100]), 2)
  else
    Ligne(1, 'Pilote NVIDIA', 'CUDA 12.6', 'récent', '?', 1);

  N := Note(PcVram10, {#MinVram}, {#RecoVram});
  if PcGpu = '' then N := 0;
  if PcVram10 >= 0 then Txt := Dixiemes(PcVram10) + ' Go' + Marque(N) else Txt := '—';
  Ligne(2, 'Mémoire carte graphique', '{#MinVram} Go', '{#RecoVram} Go', Txt, N);
  Abaisser(N);

  N := Note(PcRam10, {#MinRam}, {#RecoRam});
  if PcRam10 >= 0 then Txt := Dixiemes(PcRam10) + ' Go' + Marque(N) else Txt := '?';
  Ligne(3, 'Mémoire vive (RAM)', '{#MinRam} Go', '{#RecoRam} Go', Txt, N);
  Abaisser(N);

  if PcCoeurs >= 0 then N := Note(PcCoeurs * 10, {#MinCoeurs}, {#RecoCoeurs}) else N := -1;
  if PcCoeurs >= 0 then Txt := IntToStr(PcCoeurs) + Marque(N) else Txt := '?';
  Ligne(4, 'Cœurs du processeur', '{#MinCoeurs}', '{#RecoCoeurs}', Txt, N);
  Abaisser(N);

  Disque10 := DisqueLibre10;
  N := Note(Disque10, {#MinDisque}, {#RecoDisque});
  if Disque10 >= 0 then Txt := Dixiemes(Disque10) + ' Go' + Marque(N) else Txt := '?';
  Ligne(5, 'Disque libre (' + ExtractFileDrive(WizardDirValue) + ')', '{#MinDisque} Go', '{#RecoDisque} Go', Txt, N);
  Abaisser(N);

  VerdictLabel := NouveauTexte(0, ScaleY(24 + 6 * 22 + 12), PcPage.SurfaceWidth, '', True);
  VerdictLabel.WordWrap := True;
  VerdictLabel.Height := ScaleY(60);
  case Niveau of
    NIV_RECOMMANDEE: VerdictLabel.Caption := 'Configuration recommandée.';
    NIV_MINIMUM: VerdictLabel.Caption := 'Configuration minimum : le traitement sera plus long.';
    NIV_INSUFFISANTE:
      VerdictLabel.Caption := 'Sous la configuration minimum : temps de traitement très longs, erreurs possibles.';
  else
    begin
      if PcGpu = '' then
        VerdictLabel.Caption := 'Aucune carte graphique NVIDIA détectée. Si vous en avez une, installez son pilote ' +
          '(nvidia.com/drivers) puis relancez l''installation.'
      else
        VerdictLabel.Caption := 'Pilote NVIDIA trop ancien : installez le dernier (nvidia.com/drivers), puis relancez.';
    end;
  end;

  ForceBox := TNewCheckBox.Create(PcPage);
  ForceBox.Parent := PcPage.Surface;
  ForceBox.Top := VerdictLabel.Top + VerdictLabel.Height + ScaleY(4);
  ForceBox.Width := PcPage.SurfaceWidth;
  ForceBox.Height := ScaleY(20);
  ForceBox.Caption := 'J''ai compris : installer quand même';
  ForceBox.Visible := Niveau = NIV_INSUFFISANTE;
end;

{ ------------------------------------------------------------------ assistant }
procedure InitializeWizard;
begin
  PcPage := CreateCustomPage(wpSelectDir, 'Vérification du PC',
    'Scribo compare votre PC à la configuration requise.');
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if CurPageID = PcPage.ID then
  begin
    if not PcDetecte then
    begin
      WizardForm.NextButton.Enabled := False;
      PcPage.Description := 'Analyse de votre PC…';
      WizardForm.Update;
      DetecterPc;
      PcPage.Description := 'Scribo compare votre PC à la configuration requise.';
      WizardForm.NextButton.Enabled := True;
    end;
    RemplirPagePc;
  end;
  if (CurPageID = wpFinished) and EchecComposants then
  begin
    WizardForm.FinishedHeadingLabel.Caption := 'Installation incomplète';
    WizardForm.FinishedLabel.Caption := 'Le téléchargement des composants a échoué. Relancez l''installateur : ' +
      'il reprendra où il s''est arrêté.' + #13#10#13#10 + 'Détails : ' + ExpandConstant('{app}\install.log');
  end;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if CurPageID = PcPage.ID then
  begin
    if Niveau = NIV_INCOMPATIBLE then
    begin
      MsgBox(VerdictLabel.Caption, mbError, MB_OK);
      Result := False;
    end else if (Niveau = NIV_INSUFFISANTE) and not ForceBox.Checked then
    begin
      MsgBox('Cochez « J''ai compris : installer quand même » pour continuer.', mbInformation, MB_OK);
      Result := False;
    end;
  end;
end;

{ ------------------------------------------------------------------ composants (install.ps1) }
{ Retire les codes couleur ANSI et garde le dernier segment après un retour chariot (barres de progression) }
function Nettoyer(const S: String): String;
var
  I: Integer;
  C: Char;
  Esc: Boolean;
begin
  Result := '';
  Esc := False;
  for I := 1 to Length(S) do
  begin
    C := S[I];
    if C = #13 then
    begin
      if Trim(Copy(S, I + 1, MaxInt)) <> '' then Result := '';
    end
    else if C = #27 then Esc := True
    else if Esc then
    begin
      if ((C >= 'A') and (C <= 'Z')) or ((C >= 'a') and (C <= 'z')) then Esc := False;
    end
    else if C >= ' ' then Result := Result + C;
  end;
  Result := Trim(Result);
end;

procedure Etape(Debut, Fin: Integer; const Texte: String);
begin
  EtapeDebut := Debut; EtapeFin := Fin; Avance := Debut;
  WizardForm.StatusLabel.Caption := Texte;
  WizardForm.ProgressGauge.Position := Debut;
end;

procedure JournalInstall(const S: String; const Error, FirstLine: Boolean);
var
  L: String;
begin
  if Error then Exit;
  L := Nettoyer(S);
  if L = '' then Exit;
  Log(L);
  if Pos('=== ', L) = 1 then
  begin
    { « === 4/8 PyTorch CUDA === » : étapes de install.ps1, poids mesurés grossièrement }
    if Pos('=== 1/8', L) = 1 then Etape(0, 20, 'Vérification du PC…')
    else if Pos('=== 2/8', L) = 1 then Etape(20, 120, 'Installation des outils (uv, ffmpeg, Ollama)…')
    else if Pos('=== 3/8', L) = 1 then Etape(120, 150, 'Préparation de Python…')
    else if Pos('=== 4/8', L) = 1 then Etape(150, 400, 'Téléchargement de PyTorch (environ 2,5 Go)…')
    else if Pos('=== 5/8', L) = 1 then Etape(400, 550, 'Installation des bibliothèques…')
    else if Pos('=== 6/8', L) = 1 then Etape(550, 560, 'Module de capture audio…')
    else if Pos('=== 7/8', L) = 1 then Etape(560, 570, 'Configuration…')
    else if Pos('=== 8/8', L) = 1 then Etape(570, 950, 'Téléchargement des modèles d''IA (environ 17 Go)…')
    else Etape(950, 1000, 'Vérification finale…');
  end else
  begin
    DerniereLigne := L;
    if Length(L) > 110 then L := Copy(L, 1, 107) + '…';
    WizardForm.FilenameLabel.Caption := L;
    { avance lente dans l'étape en cours, sans jamais l'atteindre }
    Avance := Avance + (EtapeFin - Avance) div 40;
    WizardForm.ProgressGauge.Position := Avance;
  end;
end;

procedure InstallerComposants;
var
  Code: Integer;
  Ok: Boolean;
begin
  WizardForm.ProgressGauge.Min := 0;
  WizardForm.ProgressGauge.Max := 1000;
  Etape(0, 20, 'Installation des composants : comptez 20 à 60 minutes…');
  WizardForm.FilenameLabel.Caption := 'Ne fermez pas cette fenêtre.';
  try
    Ok := ExecAndLogOutput(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
      '-NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{app}\install.ps1') + '" -DepuisInstallateur',
      ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, Code, @JournalInstall);
  except
    Ok := False;
    DerniereLigne := GetExceptionMessage;
  end;
  EchecComposants := (not Ok) or (Code <> 0);
  if EchecComposants then
  begin
    Log(Format('install.ps1 : échec (code %d)', [Code]));
    if not WizardSilent then
      MsgBox('Échec : ' + DerniereLigne + #13#10#13#10 + 'Relancez l''installateur pour reprendre.' + #13#10 +
        'Détails : ' + ExpandConstant('{app}\install.log'), mbError, MB_OK);
  end else
    WizardForm.ProgressGauge.Position := 1000;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then InstallerComposants;
end;

function ComposantsOk: Boolean;
begin
  Result := not EchecComposants;
end;

{ ------------------------------------------------------------------ désinstallation }
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  App: String;
  F: TFindRec;
  Nom: String;
begin
  App := ExpandConstant('{app}');
  if CurUninstallStep = usUninstall then
  begin
    SupprimerDonnees := False;
    if not UninstallSilent then
      SupprimerDonnees := MsgBox('Supprimer aussi vos réunions, voix, agents, lexique et réglages ?' + #13#10#13#10 +
        'Non : ils restent dans ' + App + '.',
        mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES;
  end;
  if CurUninstallStep = usPostUninstall then
  begin
    { tout ce qui n'est pas à vous : Python, modèles d'IA (~9 Go), fichiers ajoutés par les mises à jour }
    if FindFirst(App + '\*', F) then
    try
      repeat
        Nom := F.Name;
        if (Nom = '.') or (Nom = '..') or (Pos('unins', Lowercase(Nom)) = 1) then Continue;
        if not SupprimerDonnees and ((Nom = 'reunions') or (Nom = 'knowledge') or (Nom = 'config.yaml')) then Continue;
        if F.Attributes and FILE_ATTRIBUTE_DIRECTORY <> 0 then
          DelTree(App + '\' + Nom, True, True, True)
        else
          DeleteFile(App + '\' + Nom);
      until not FindNext(F);
    finally
      FindClose(F);
    end;
    RemoveDir(App);
    if not UninstallSilent then
      MsgBox('Scribo est désinstallé.' + #13#10#13#10 +
        'Ollama (moteur des comptes rendus, environ 8 Go) s''installe à part : désinstallez-le dans Paramètres > Applications ' +
        'si vous ne vous en servez pas.',
        mbInformation, MB_OK);
  end;
end;
