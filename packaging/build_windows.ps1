# Build the Windows program and its release zip.  Run from the repository root in PowerShell:
#
#     powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1
#
# Needs: Windows 10/11 x64, Python 3.10-3.13 (64-bit) on PATH as "python".
# Output: dist\PrizeBondManager\PrizeBondManager.exe and dist\PrizeBondManager-<version>-windows-x64.zip
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

if (-not (Test-Path .venv-build)) { python -m venv .venv-build }
$py = ".venv-build\Scripts\python.exe"
& $py -m pip install --upgrade pip
& $py -m pip install -r requirements.txt -r packaging\requirements-build.txt
if ($LASTEXITCODE) { throw "pip install failed" }

$version = (& $py packaging\make_version_info.py).Trim()
& $py -m PyInstaller --noconfirm --clean packaging\prize_bond_manager.spec
if ($LASTEXITCODE) { throw "PyInstaller failed" }

# Build check: the packaged program opens every page on a temporary demo database.
$env:QT_QPA_PLATFORM = "offscreen"
$run = Start-Process -FilePath dist\PrizeBondManager\PrizeBondManager.exe `
        -ArgumentList "--smoke-test" -Wait -PassThru -NoNewWindow
Remove-Item Env:QT_QPA_PLATFORM
if ($run.ExitCode -ne 0) { throw "Smoke test of the .exe failed (exit code $($run.ExitCode))" }

Copy-Item -Recurse -Force sample_data dist\PrizeBondManager\sample_data
Copy-Item -Force README.md, CHANGELOG.md dist\PrizeBondManager\
$zip = "dist\PrizeBondManager-$version-windows-x64.zip"
if (Test-Path $zip) { Remove-Item $zip }
Compress-Archive -Path dist\PrizeBondManager -DestinationPath $zip
Get-FileHash -Algorithm SHA256 $zip | ForEach-Object { "$($_.Hash)  $(Split-Path $zip -Leaf)" } |
    Set-Content "$zip.sha256"
Write-Host "Built $zip"
