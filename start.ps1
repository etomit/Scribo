<#
.SYNOPSIS
  Lance Scribo, 100 % hors ligne : l'interface s'ouvre dans sa propre fenêtre Windows.
  Fermer la fenêtre quitte l'outil. Journal : data\rpma.log
.PARAMETER Navigateur      Ouvre l'interface dans le navigateur (http://127.0.0.1:7860) au lieu de sa fenêtre.
.PARAMETER SansNavigateur  Serveur seul : n'ouvre ni fenêtre ni navigateur.
#>
param([switch]$Navigateur, [switch]$SansNavigateur)

# Les erreurs des programmes externes sont vérifiées via $LASTEXITCODE
$ErrorActionPreference = "Continue"
Set-Location -Path $PSScriptRoot
$Py = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $Py)) {
    Write-Host "Environnement absent : lancez d'abord .\install.ps1" -ForegroundColor Red
    exit 1
}

# Aucun accès réseau pour les modèles : tout est déjà téléchargé.
$env:RPMA_OFFLINE = "1"
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"

# Ollama (compte rendu) : démarré s'il ne tourne pas déjà
function Test-Ollama { try { Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/tags" -TimeoutSec 2 | Out-Null; return $true } catch { return $false } }
if (-not (Test-Ollama)) {
    if (Get-Command ollama -ErrorAction SilentlyContinue) {
        Start-Process -FilePath "ollama" -ArgumentList "serve" -WindowStyle Hidden
        Write-Host "Ollama démarré en arrière-plan."
    } else {
        Write-Host "Ollama introuvable : le compte rendu LLM sera indisponible." -ForegroundColor Yellow
    }
}

Write-Host "Scribo — fenêtre de l'interface en cours d'ouverture (la fermer pour quitter)" -ForegroundColor Cyan
Write-Host "Rappel : prévenez les participants qu'ils sont enregistrés." -ForegroundColor Yellow
$args2 = @("-m", "rpma", "serve")
if ($SansNavigateur) { $args2 += "--no-browser" } elseif ($Navigateur) { $args2 += "--navigateur" }
& $Py @args2
