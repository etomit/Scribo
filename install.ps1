<#
.SYNOPSIS
  Installation reproductible de Scribo (Windows 10 2004+ / Windows 11, GPU NVIDIA).

.DESCRIPTION
  1. Vérifie Windows, l'espace disque, le pilote NVIDIA et la version CUDA qu'il supporte.
  2. Installe si besoin (winget) : uv, ffmpeg, Ollama, Visual C++ Redistributable.
  3. Crée l'environnement Python isolé .venv (Python 3.12 géré par uv).
  4. Installe PyTorch CUDA adapté au pilote, puis les dépendances (verrouillées dans requirements.lock.txt).
  5. Vérifie le module natif de capture par processus (native\bin\proccap.exe).
  6. Enregistre le jeton Hugging Face dans le Gestionnaire d'identifiants Windows (jamais dans le dépôt).
  7. Télécharge les modèles (Whisper, bge-m3, ECAPA, pyannote) et le LLM Ollama.
  8. Lance le diagnostic.

  Lancement (PowerShell, dans le dossier du projet) :
      powershell -ExecutionPolicy Bypass -File .\install.ps1

.PARAMETER Token        Jeton Hugging Face (sinon demandé de façon masquée). « aucun » pour ignorer pyannote.
.PARAMETER ModeleLLM    Modèle Ollama à installer (sinon : liste de candidats, le premier disponible).
.PARAMETER SansModeles  N'installe pas les modèles (pour réinstaller seulement le code).
.PARAMETER SansOllama   N'installe pas Ollama ni de LLM.
.PARAMETER Recompiler   Recompile proccap.exe (nécessite Visual Studio Build Tools ou MinGW).
.PARAMETER Bancs        Télécharge aussi les modèles des bancs d'essai (medium, large-v2…).
.PARAMETER DepuisInstallateur  Lancé par Scribo-Setup.exe : aucune question (pas de jeton Hugging Face,
                        diarisation de repli), sortie UTF-8 lue par l'assistant, raccourcis créés par l'assistant.
#>
param(
    [string]$Token = "",
    [string]$ModeleLLM = "",
    [switch]$SansModeles,
    [switch]$SansOllama,
    [switch]$Recompiler,
    [switch]$Bancs,
    [switch]$DepuisInstallateur
)

# Les erreurs des programmes externes sont vérifiées via $LASTEXITCODE
$ErrorActionPreference = "Continue"
# Sortie des programmes en UTF-8. Sans cela, Python dont la sortie passe par un tube (« | Out-Host », assistant
# d'installation) écrit en cp1252 et plante sur « → » ou « ≥ » : les modèles n'étaient pas téléchargés (mesuré).
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch { }
$OutputEncoding = [Text.Encoding]::UTF8
if ($DepuisInstallateur) {
    # lancé par l'assistant d'installation : aucune question possible
    if (-not $Token) { $Token = "aucun" }
}
Set-Location -Path $PSScriptRoot
$Root = $PSScriptRoot
$Py = Join-Path $Root ".venv\Scripts\python.exe"
$LogFile = Join-Path $Root "install.log"
Start-Transcript -Path $LogFile -Append | Out-Null

function Etape([string]$m) { Write-Host ""; Write-Host "=== $m ===" -ForegroundColor Cyan }
function Ok([string]$m)    { Write-Host "  [OK] $m" -ForegroundColor Green }
function Warn([string]$m)  { Write-Host "  [!!] $m" -ForegroundColor Yellow }
function Fail([string]$m)  { Write-Host "  [ERREUR] $m" -ForegroundColor Red; Stop-Transcript | Out-Null; exit 1 }
function Refresh-Path {
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" +
                [Environment]::GetEnvironmentVariable("Path", "User") + ";" +
                (Join-Path $env:USERPROFILE ".local\bin")
}
function Has([string]$cmd) { return [bool](Get-Command $cmd -ErrorAction SilentlyContinue) }

# -----------------------------------------------------------------------------
Etape "1/8 Vérification du système"
$build = [Environment]::OSVersion.Version.Build
if ($build -lt 19041) { Fail "Windows 10 version 2004 (build 19041) minimum requis pour la capture par processus (build actuel : $build)." }
Ok "Windows build $build"

$drive = (Split-Path -Qualifier $Root).TrimEnd(':')
$free = [math]::Round((Get-PSDrive $drive).Free / 1GB, 1)
if ($free -lt 30) { Warn "Espace libre sur ${drive}: $free Go (30 Go recommandés : modèles ~20 Go)." } else { Ok "Espace libre sur ${drive}: $free Go" }

$cudaMax = 0.0
if (Has "nvidia-smi") {
    $gpu = (& nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader) -join " / "
    $head = (& nvidia-smi) -join "`n"
    # Pilotes récents (≥ 600) : « CUDA UMD Version: 13.4 » au lieu de « CUDA Version: 13.4 »
    if ($head -match "CUDA (?:UMD )?Version:\s*([0-9]+\.[0-9]+)") { $cudaMax = [double]::Parse($Matches[1], [Globalization.CultureInfo]::InvariantCulture) }
    Ok "GPU : $gpu ; CUDA max supporté par le pilote : $cudaMax"
    if ($cudaMax -lt 12.6) { Fail "Pilote NVIDIA trop ancien (CUDA $cudaMax). Installez le dernier pilote Game Ready / Studio puis relancez." }
} else {
    Fail "nvidia-smi introuvable : installez le pilote NVIDIA (https://www.nvidia.com/fr-fr/drivers/)."
}

# -----------------------------------------------------------------------------
Etape "2/8 Outils système (winget)"
$winget = Has "winget"
function Install-Tool([string]$id, [string]$cmd, [string]$label) {
    if ($cmd -and (Has $cmd)) { Ok "$label déjà présent"; return }
    if (-not $winget) { Warn "winget absent : installez $label manuellement"; return }
    Write-Host "  Installation de $label ($id)…"
    & winget install --id $id -e --silent --accept-package-agreements --accept-source-agreements | Out-Host
    Refresh-Path
    if ($cmd -and -not (Has $cmd)) { Warn "$label installé mais pas encore dans le PATH (rouvrez PowerShell si besoin)" } else { Ok "$label installé" }
}
Refresh-Path
Install-Tool "Microsoft.VCRedist.2015+.x64" "" "Visual C++ Redistributable"
Install-Tool "astral-sh.uv" "uv" "uv (gestionnaire Python)"
if (-not (Has "uv")) {
    Write-Host "  Installation de uv via le script officiel…"
    powershell -ExecutionPolicy Bypass -NoProfile -Command "irm https://astral.sh/uv/install.ps1 | iex"
    Refresh-Path
    if (-not (Has "uv")) { Fail "uv introuvable après installation." }
}
Install-Tool "Gyan.FFmpeg" "ffmpeg" "ffmpeg"
if (-not $SansOllama) { Install-Tool "Ollama.Ollama" "ollama" "Ollama" }

# -----------------------------------------------------------------------------
Etape "3/8 Environnement Python isolé (.venv)"
# Python géré par uv et cache uv DANS le projet (.uv\, non versionné), hors d'AppData :
# installation autonome, facile à purger, et insensible à la redirection d'AppData\Roaming
# que subissent les processus lancés depuis une application empaquetée (MSIX), qui casse
# la jonction « cpython-3.12-… » créée par uv.
if (-not $env:UV_PYTHON_INSTALL_DIR) { $env:UV_PYTHON_INSTALL_DIR = Join-Path $Root ".uv\python" }
if (-not $env:UV_CACHE_DIR)          { $env:UV_CACHE_DIR = Join-Path $Root ".uv\cache" }
if (-not (Test-Path $Py)) {
    if (Test-Path (Join-Path $Root ".venv")) { Remove-Item -Recurse -Force (Join-Path $Root ".venv") }
    & uv venv .venv --python 3.12 | Out-Host
    if ($LASTEXITCODE -ne 0) { Fail "Création de .venv impossible" }
}
Ok (& $Py --version)

# -----------------------------------------------------------------------------
Etape "4/8 PyTorch CUDA"
$torchOk = $false
& $Py -c "import torch,sys; sys.exit(0 if torch.cuda.is_available() else 1)" | Out-Null
if ($LASTEXITCODE -eq 0) { $torchOk = $true; Ok "PyTorch CUDA déjà installé" }
if (-not $torchOk) {
    # On essaie la variante CUDA la plus récente compatible avec le pilote.
    $variants = @(@("cu132", 13.2), @("cu130", 13.0), @("cu129", 12.9), @("cu128", 12.8), @("cu126", 12.6))
    foreach ($v in $variants) {
        if ($cudaMax -lt $v[1]) { continue }
        $idx = "https://download.pytorch.org/whl/" + $v[0]
        Write-Host "  Essai de PyTorch $($v[0])…"
        & uv pip install --python $Py torch torchaudio --index-url $idx | Out-Host
        if ($LASTEXITCODE -eq 0) {
            & $Py -c "import torch,sys; sys.exit(0 if torch.cuda.is_available() else 1)"
            if ($LASTEXITCODE -eq 0) { $torchOk = $true; Ok "PyTorch $($v[0]) avec CUDA"; break }
        }
    }
    if (-not $torchOk) { Fail "Impossible d'installer PyTorch avec CUDA (voir install.log)." }
}

# -----------------------------------------------------------------------------
Etape "5/8 Dépendances Python"
$lock = Join-Path $Root "requirements.lock.txt"
if (Test-Path $lock) {
    Write-Host "  Installation des versions verrouillées (requirements.lock.txt)…"
    & uv pip install --python $Py -r $lock | Out-Host
} else {
    & uv pip install --python $Py -r requirements.txt | Out-Host
}
if ($LASTEXITCODE -ne 0) { Fail "Installation des dépendances impossible (voir install.log)." }
if (-not (Test-Path $lock)) {
    $lines = & uv pip freeze --python $Py | Where-Object { $_ -notmatch "^(torch|torchaudio)==" }
    [IO.File]::WriteAllLines($lock, [string[]]$lines)
    Ok "Versions verrouillées dans requirements.lock.txt (installation reproductible)"
}

# CTranslate2 (faster-whisper) a besoin de cuBLAS / cuDNN pour SA version de CUDA, qui peut
# différer de celle de PyTorch (ex. CTranslate2 4.9 = CUDA 12, torch cu132 = CUDA 13).
# get_cuda_device_count() ne charge pas cuBLAS : on vérifie donc les DLL elles-mêmes.
$missing = & $Py -c "import rpma.env as e; print(' '.join(e.missing_ctranslate2_cuda_dlls()))"
if ($missing) {
    Warn "DLL CUDA manquantes pour CTranslate2 : $missing — ajout des paquets nvidia-* correspondants"
    # Version majeure de CUDA attendue par CTranslate2 : donnée par le nom de cuBLAS (12 par défaut)
    $cuMaj = "12"
    if ($missing -match "cublas(?:lt)?64_(\d+)\.dll") { $cuMaj = $Matches[1] }
    $pkgs = @()
    foreach ($d in ($missing -split " ")) {
        if ($d -match "^cublas") { $pkgs += "nvidia-cublas-cu$cuMaj" }
        elseif ($d -match "^cudnn\w*64_(\d+)\.dll$") { $pkgs += "nvidia-cudnn-cu$cuMaj>=$($Matches[1]),<$([int]$Matches[1] + 1)" }
    }
    # @( ) : avec un seul paquet, Select-Object rend une chaîne, que « @pkgs » passerait lettre par lettre à uv
    $pkgs = @($pkgs | Select-Object -Unique)
    if ($pkgs) { & uv pip install --python $Py @pkgs | Out-Host }
    $missing = & $Py -c "import rpma.env as e; print(' '.join(e.missing_ctranslate2_cuda_dlls()))"
    if ($missing) { Fail "DLL CUDA toujours introuvables pour CTranslate2 : $missing (voir README, Dépannage)." }
}
Ok "Dépendances installées (DLL CUDA de CTranslate2 chargeables)"

# -----------------------------------------------------------------------------
Etape "6/8 Module natif de capture par processus"
$exe = Join-Path $Root "native\bin\proccap.exe"
if ($Recompiler -or -not (Test-Path $exe)) {
    & powershell -ExecutionPolicy Bypass -File (Join-Path $Root "native\build.ps1")
}
if (-not (Test-Path $exe)) { Fail "native\bin\proccap.exe absent (lancez native\build.ps1)." }
$ver = & $exe --version
Ok "proccap : $ver"

# -----------------------------------------------------------------------------
Etape "7/8 Jeton Hugging Face (diarisation pyannote)"
$hasTok = & $Py -c "import rpma.env as e; e.setup(); from rpma.secrets import get_hf_token; print('1' if get_hf_token() else '0')"
if ($Token -eq "aucun") {
    Warn "Pas de jeton : la diarisation utilisera la méthode de repli (moins précise)."
} elseif ($hasTok -eq "1" -and -not $Token) {
    Ok "Jeton déjà enregistré dans le Gestionnaire d'identifiants Windows"
} else {
    Write-Host "  1) Créez un jeton « Read » : https://huggingface.co/settings/tokens"
    Write-Host "  2) Acceptez les conditions (connecté avec le même compte) :"
    Write-Host "     https://huggingface.co/pyannote/speaker-diarization-community-1"
    Write-Host "     https://huggingface.co/pyannote/wespeaker-voxceleb-resnet34-LM"
    if (-not $Token) {
        $sec = Read-Host "  Collez le jeton (saisie masquée, Entrée vide pour ignorer)" -AsSecureString
        $Token = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec))
    }
    if ($Token) {
        $env:RPMA_TOKEN_IN = $Token
        & $Py -m rpma token | Out-Host
        Remove-Item Env:\RPMA_TOKEN_IN
        $Token = ""
    } else { Warn "Jeton ignoré : diarisation de repli." }
}

# -----------------------------------------------------------------------------
Etape "8/8 Modèles"
if (-not $SansModeles) {
    $env:RPMA_OFFLINE = "0"
    $extra = @()
    if ($Bancs) { $extra = @("--extra-whisper", "medium", "large-v2", "distil-large-v3") }
    & $Py -m rpma telecharger-modeles @extra | Out-Host
    if ($LASTEXITCODE -ne 0) { Warn "Certains modèles n'ont pas pu être téléchargés (voir ci-dessus)." } else { Ok "Modèles ASR / embeddings / voix téléchargés" }

    if (-not $SansOllama -and (Has "ollama")) {
        function Test-Ollama { try { Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/tags" -TimeoutSec 3 | Out-Null; return $true } catch { return $false } }
        if (-not (Test-Ollama)) { Start-Process -FilePath "ollama" -ArgumentList "serve" -WindowStyle Hidden; Start-Sleep -Seconds 4 }
        $candidats = @()
        if ($ModeleLLM) { $candidats += $ModeleLLM }
        $candidats += & $Py -c "import rpma.env as e; e.setup(); from rpma.config import Config; print(Config.load().llm.modele)"
        $candidats += @("ministral-3:14b", "qwen3:14b", "gemma3:12b", "mistral-small3.2:24b", "qwen2.5:14b")
        $choisi = ""
        foreach ($m in ($candidats | Select-Object -Unique)) {
            Write-Host "  ollama pull $m…"
            & ollama pull $m | Out-Host
            if ($LASTEXITCODE -eq 0) { $choisi = $m; break }
            Warn "$m indisponible, essai suivant"
        }
        if ($choisi) {
            & $Py -m rpma choisir-llm $choisi | Out-Host
            Ok "LLM : $choisi (comparez d'autres modèles avec tools\bench_llm.py)"
        } else { Warn "Aucun LLM n'a pu être téléchargé : le compte rendu nécessitera « ollama pull <modèle> »." }
    }
}

# -----------------------------------------------------------------------------
Etape "Diagnostic"
$env:RPMA_OFFLINE = "1"
& $Py -m rpma diagnostic --whisper | Out-Host

# Raccourcis : créés (et retirés à la désinstallation) par l'assistant quand il nous lance.
# Raccourci sur le Bureau : pythonw.exe (aucune console, seule la fenêtre de l'interface s'ouvre).
# « powershell -WindowStyle Hidden » laissait une fenêtre Windows Terminal visible sous Windows 11.
if (-not $DepuisInstallateur) { try {
    $sh = New-Object -ComObject WScript.Shell
    # Bureau + menu Démarrer (recherche Windows, épinglage possible)
    foreach ($dir in @([Environment]::GetFolderPath("Desktop"), [Environment]::GetFolderPath("Programs"))) {
        $lnk = Join-Path $dir "Scribo.lnk"
        $s = $sh.CreateShortcut($lnk)
        $s.TargetPath = Join-Path $Root ".venv\Scripts\pythonw.exe"
        $s.Arguments = "-m rpma.bureau"
        $s.WorkingDirectory = $Root
        $s.IconLocation = Join-Path $Root "rpma\ui\static\rpma.ico"
        $s.Description = "Scribo (comptes rendus de réunions, 100 % local)"
        $s.Save()
    }
    Ok "Raccourcis créés : Bureau et menu Démarrer"
} catch { Warn "Raccourci non créé : $_" } }

Write-Host ""
Write-Host "Installation terminée. Lancez : .\start.ps1" -ForegroundColor Green
Write-Host "Rappel : prévenez toujours les participants qu'ils sont enregistrés." -ForegroundColor Yellow
Stop-Transcript | Out-Null
