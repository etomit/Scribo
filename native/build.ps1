<#
  Compile native\proccap\proccap.cpp -> native\bin\proccap.exe
  Utilise MSVC (Visual Studio Build Tools) si disponible, sinon MinGW-w64 (g++).
  Un exécutable précompilé est déjà fourni dans native\bin : ce script ne sert que si vous modifiez la source.
#>
# Les erreurs des programmes externes sont vérifiées via $LASTEXITCODE
$ErrorActionPreference = "Continue"
$src = Join-Path $PSScriptRoot "proccap\proccap.cpp"
$out = Join-Path $PSScriptRoot "bin"
New-Item -ItemType Directory -Force -Path $out | Out-Null

$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
if (Test-Path $vswhere) {
    $vs = & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
    if ($vs) {
        $vcvars = Join-Path $vs "VC\Auxiliary\Build\vcvars64.bat"
        Write-Host "Compilation MSVC…"
        cmd /c "`"$vcvars`" >nul && cd /d `"$out`" && cl /nologo /O2 /EHsc /std:c++17 /DUNICODE /D_UNICODE `"$src`" /Fe:proccap.exe /link ole32.lib"
        if ($LASTEXITCODE -eq 0) { Remove-Item (Join-Path $out "*.obj") -ErrorAction SilentlyContinue; Write-Host "OK : $out\proccap.exe"; exit 0 }
    }
}
if (Get-Command g++ -ErrorAction SilentlyContinue) {
    Write-Host "Compilation MinGW…"
    & g++ -O2 -std=c++17 -static -municode $src -lole32 -o (Join-Path $out "proccap.exe")
    if ($LASTEXITCODE -eq 0) { Write-Host "OK : $out\proccap.exe"; exit 0 }
}
Write-Host "Aucun compilateur trouvé (installez « Visual Studio Build Tools » avec « Développement Desktop en C++ »)." -ForegroundColor Red
exit 1
