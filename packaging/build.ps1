# Builds dist\TikTokContentManager\TikTokContentManager.exe, self-tests it and zips it.
# Usage (from anywhere):  powershell -ExecutionPolicy Bypass -File packaging\build.ps1 [-Network]
param([switch]$Network)
$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { throw "Virtual environment not found. Create it first (see README)." }
Set-Location $root

Write-Host "== Running tests"
& $python -m pytest -q
if ($LASTEXITCODE -ne 0) { throw "Tests failed; not building." }

if (-not (Test-Path "assets\app.ico")) {
    Write-Host "== Creating icon"
    & $python packaging\make_icon.py
}

# Python 3.13.0 venvs can't locate Tcl/Tk (same issue config/tk_env.py fixes at runtime);
# without this PyInstaller reports "tkinter installation is broken" and leaves Tk out.
$base = (& $python -c "import sys; print(sys.base_prefix)").Trim()
$tcl = Get-ChildItem (Join-Path $base "tcl") -Directory -Filter "tcl8.*" | Where-Object { Test-Path (Join-Path $_.FullName "init.tcl") } | Select-Object -Last 1
$tk = Get-ChildItem (Join-Path $base "tcl") -Directory -Filter "tk8.*" | Where-Object { Test-Path (Join-Path $_.FullName "tk.tcl") } | Select-Object -Last 1
if (-not $tcl -or -not $tk) { throw "Tcl/Tk not found under $base\tcl" }
$env:TCL_LIBRARY = $tcl.FullName
$env:TK_LIBRARY = $tk.FullName

Write-Host "== Building with PyInstaller"
& $python -m PyInstaller --noconfirm --clean --distpath dist --workpath build packaging\TikTokContentManager.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }

$exe = Join-Path $root "dist\TikTokContentManager\TikTokContentManager.exe"
$report = Join-Path $root "dist\self-test-report.txt"
Write-Host "== Self-testing the packaged app"
$testArgs = @("--self-test", $report)
if ($Network) { $testArgs += "--network" }
$proc = Start-Process -FilePath $exe -ArgumentList $testArgs -Wait -PassThru
Get-Content $report -Encoding UTF8
if ($proc.ExitCode -ne 0) { throw "Packaged self-test failed (see $report)." }

$version = (Select-String -Path "config\settings.py" -Pattern 'APP_VERSION = "([\d.]+)"').Matches[0].Groups[1].Value
$zip = Join-Path $root "dist\TikTokContentManager-$version-win64.zip"
Write-Host "== Creating $zip"
if (Test-Path $zip) { Remove-Item $zip }
Compress-Archive -Path "dist\TikTokContentManager" -DestinationPath $zip

# Installer (optional): needs Inno Setup 6 or 7 (https://jrsoftware.org/isinfo.php).
$iscc = @("${env:ProgramFiles(x86)}", "$env:ProgramFiles", "$env:LOCALAPPDATA\Programs") |
    Where-Object { $_ -and (Test-Path $_) } |
    ForEach-Object { Get-ChildItem $_ -Directory -Filter "Inno Setup*" -ErrorAction SilentlyContinue } |
    Sort-Object Name -Descending |
    ForEach-Object { Join-Path $_.FullName "ISCC.exe" } |
    Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { $iscc = (Get-Command iscc -ErrorAction SilentlyContinue).Source }
if ($iscc) {
    Write-Host "== Building installer"
    & $iscc /Q "/DAppVersion=$version" packaging\installer.iss
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed." }
    Write-Host "Installer: $(Join-Path $root "dist\TikTokContentManager-Setup-$version.exe")"
} else {
    Write-Host "== Skipping installer: Inno Setup 6 is not installed (the zip is ready)."
}
Write-Host "Done: $exe"
