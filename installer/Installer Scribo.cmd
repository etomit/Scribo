@echo off
rem Scribo - installateur : telecharge la derniere version publiee puis lance install.ps1.
rem A envoyer tel quel. Double-cliquez dessus (Windows peut demander confirmation : "Informations
rem complementaires" > "Executer quand meme").
title Installation de Scribo
powershell -NoProfile -ExecutionPolicy Bypass -Command "$m = '#SCRIBO' + '-PS#'; iex (((Get-Content -LiteralPath '%~f0' -Raw) -split $m)[1])"
echo.
pause
exit /b
#SCRIBO-PS#
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$repo = 'etomit/Scribo'
try {
    Write-Host ''
    Write-Host '  Scribo - installation' -ForegroundColor Cyan
    Write-Host '  Greffier de reunion RP, 100 % local. Necessite Windows 10/11 et une carte graphique NVIDIA.'
    Write-Host ''
    $def = 'C:\Scribo'
    $dir = Read-Host "  Dossier d'installation (Entree = $def)"
    if ([string]::IsNullOrWhiteSpace($dir)) { $dir = $def }
    $dir = $dir.Trim().Trim('"')
    # ---------------------------------------------------------------- configuration du PC
    # Memes valeurs que rpma/sysreq.py (un test verifie qu'elles concordent)
    $min  = @{vram=8; ram=16; coeurs=6; disque=35}
    $reco = @{vram=12; ram=32; coeurs=8; disque=50}
    $pc = @{vram=$null; gpu=$null}
    $pc.build = [Environment]::OSVersion.Version.Build
    $pc.ram = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB, 1)
    $pc.coeurs = (Get-CimInstance Win32_Processor | Measure-Object -Property NumberOfCores -Sum).Sum
    $drive = (Split-Path -Qualifier $dir).TrimEnd(':')
    $pc.disque = [math]::Round((Get-PSDrive -Name $drive).Free / 1GB, 1)
    if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
        $l = ((& nvidia-smi --query-gpu=name,memory.total --format=csv,noheader,nounits) | Select-Object -First 1) -split ','
        $pc.gpu = $l[0].Trim(); $pc.vram = [math]::Round([double]$l[1].Trim() / 1024, 1)
    }
    # tolerance de 6 % : une barrette de 16 Go est vue comme ~15,8 Go
    function Test-Req($v, $seuil) { return ($null -ne $v) -and ($v -ge 0.94 * $seuil) }
    Write-Host '  Configuration requise           Minimum      Recommande     Votre PC'
    Write-Host '  ------------------------------  -----------  -------------  ---------------------'
    $gpuTxt = if ($pc.gpu) { "$($pc.gpu)" } else { 'aucune NVIDIA' }
    Write-Host ('  {0,-30}  {1,-11}  {2,-13}  {3}' -f 'Carte graphique NVIDIA', 'oui', 'RTX 30/40/50', $gpuTxt)
    $rows = @(@('Memoire carte graphique (Go)', 'vram'), @('Memoire vive RAM (Go)', 'ram'),
              @('Coeurs du processeur', 'coeurs'), @("Disque libre sur ${drive}: (Go)", 'disque'))
    $niveau = 'recommandee'
    foreach ($r in $rows) {
        $k = $r[1]; $v = $pc[$k]
        $mark = if (Test-Req $v $reco[$k]) { 'OK' } elseif (Test-Req $v $min[$k]) { 'juste' } else { 'INSUFFISANT' }
        if ($mark -eq 'juste' -and $niveau -eq 'recommandee') { $niveau = 'minimum' }
        if ($mark -eq 'INSUFFISANT') { $niveau = 'insuffisante' }
        $vt = if ($null -ne $v) { "$v  $mark" } else { "?  INSUFFISANT" }
        Write-Host ('  {0,-30}  {1,-11}  {2,-13}  {3}' -f $r[0], $min[$k], $reco[$k], $vt)
    }
    if ($pc.build -lt 19041 -or -not $pc.gpu) { $niveau = 'incompatible' }
    Write-Host ''
    switch ($niveau) {
        'recommandee' { Write-Host '  Votre PC atteint la configuration recommandee.' -ForegroundColor Green }
        'minimum' {
            Write-Host '  Votre PC atteint le minimum mais pas la configuration recommandee : Scribo fonctionnera,' -ForegroundColor Yellow
            Write-Host '  mais le traitement apres la reunion (transcription, recap) sera plus long.' -ForegroundColor Yellow
        }
        'insuffisante' {
            Write-Host '  ATTENTION : votre PC est en dessous de la configuration minimum.' -ForegroundColor Red
            Write-Host '  Les temps de traitement risquent d''etre tres longs et des erreurs (manque de memoire) sont possibles.' -ForegroundColor Red
        }
        'incompatible' {
            Write-Host '  ATTENTION : il faut Windows 10 (2004) ou 11 et une carte graphique NVIDIA.' -ForegroundColor Red
            Write-Host '  Sans cela, Scribo ne peut pas fonctionner correctement.' -ForegroundColor Red
        }
    }
    if ($niveau -eq 'insuffisante' -or $niveau -eq 'incompatible') {
        $rep = Read-Host '  Installer quand meme ? (o/N)'
        if ($rep -notmatch '^[oOyY]') { Write-Host '  Installation annulee.'; return }
    }
    Write-Host ''
    if (Test-Path -LiteralPath (Join-Path $dir 'rpma')) {
        Write-Host "  Scribo est deja installe dans $dir : verification de l'installation."
    } else {
        Write-Host '  Recherche de la derniere version...'
        $rel = Invoke-RestMethod "https://api.github.com/repos/$repo/releases/latest" -Headers @{ 'User-Agent' = 'Scribo-installer' }
        $asset = $rel.assets | Where-Object { $_.name -match '^Scribo-v?[0-9]+\.[0-9]+\.[0-9]+\.zip$' } | Select-Object -First 1
        if (-not $asset) { throw 'Aucune version publiee trouvee.' }
        $zip = Join-Path $env:TEMP $asset.name
        Write-Host "  Telechargement de Scribo $($rel.tag_name)..."
        Invoke-WebRequest -Uri $asset.browser_download_url -OutFile $zip -UseBasicParsing
        New-Item -ItemType Directory -Force -Path $dir | Out-Null
        Expand-Archive -LiteralPath $zip -DestinationPath $dir -Force
        Remove-Item -LiteralPath $zip -Force
        Get-ChildItem -LiteralPath $dir -Recurse -File | Unblock-File
    }
    Write-Host ''
    Write-Host '  Installation des composants (Python, modeles d''IA...) : comptez 20 a 60 minutes selon la connexion.' -ForegroundColor Yellow
    Write-Host ''
    & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $dir 'install.ps1')
    if ($LASTEXITCODE -ne 0) { throw "L'installation a echoue (code $LASTEXITCODE). Details : $dir\install.log" }
    Write-Host ''
    Write-Host '  Termine ! Lancez Scribo avec le raccourci du Bureau. Il se mettra a jour tout seul.' -ForegroundColor Green
} catch {
    Write-Host ''
    Write-Host "  ERREUR : $($_.Exception.Message)" -ForegroundColor Red
}
