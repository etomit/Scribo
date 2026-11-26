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
