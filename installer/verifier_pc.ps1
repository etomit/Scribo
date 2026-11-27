# Detection de la configuration du PC pour l'installateur Scribo (installer/scribo.iss).
# Sortie : lignes cle=valeur, valeurs en dixiemes (ram10=159 -> 15,9 Go) pour eviter les virgules.
$ErrorActionPreference = 'SilentlyContinue'
$cs = Get-CimInstance Win32_ComputerSystem
if ($cs) { "ram10=" + [int][math]::Round($cs.TotalPhysicalMemory / 1GB * 10) }
$c = (Get-CimInstance Win32_Processor | Measure-Object -Property NumberOfCores -Sum).Sum
if ($c) { "coeurs=" + [int]$c }
$smi = (Get-Command nvidia-smi -ErrorAction SilentlyContinue).Source
if (-not $smi) {
    $p = Join-Path $env:SystemRoot 'System32\nvidia-smi.exe'
    if (Test-Path $p) { $smi = $p }
}
if ($smi) {
    $l = ((& $smi --query-gpu=name,memory.total --format=csv,noheader,nounits) | Select-Object -First 1) -split ','
    if ($l.Count -ge 2) {
        "gpu=" + $l[0].Trim()
        "vram10=" + [int][math]::Round([double]$l[1].Trim() / 1024 * 10)
    }
    # Pilotes recents : "CUDA UMD Version: 13.4" au lieu de "CUDA Version: 13.4" (cf. install.ps1)
    $head = (& $smi) -join "`n"
    if ($head -match 'CUDA (?:UMD )?Version:\s*([0-9]+)\.([0-9]+)') { "cuda100=" + ([int]$Matches[1] * 100 + [int]$Matches[2]) }
}
