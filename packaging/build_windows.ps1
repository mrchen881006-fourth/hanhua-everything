#requires -Version 5.1
<#
.SYNOPSIS
Build the Windows portable release for Hanhua Everything (汉化一切) 2.0.0.

.DESCRIPTION
1. Builds dist\hanhua.exe (console CLI) and dist\hanhua-gui.exe (windowed GUI) with PyInstaller.
2. Smoke-tests --version / doctor / discover and runs the hidden GUI self-check.
3. Builds the pure-Python wheel into dist\.
4. Stages the executables together with the repository docs/source/examples and creates
   dist\hanhua-everything-2.0.0-windows-x64.zip.
5. Writes dist\SHA256SUMS.txt.

.PARAMETER Python
Python interpreter that has PyInstaller installed. Default: "python".
  pip install pyinstaller

.EXAMPLE
powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1 -Python "C:\Path\python.exe"

No git/gh commands are run. No deployment or publishing happens here.
#>
param(
    [string]$Python = "python"
)

$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $Root
$Dist = Join-Path $Root "dist"
$Build = Join-Path $Root "build"
$PyInstallerWork = Join-Path $Build "pyinstaller"
$Release = Join-Path $Build "release"
$Stage = Join-Path $Release "hanhua-everything-2.0.0-windows-x64"
$Zip = Join-Path $Dist "hanhua-everything-2.0.0-windows-x64.zip"

foreach ($p in @($Dist, $PyInstallerWork, $Release, $Stage, $Zip)) {
    if (-not ($p.StartsWith($Root, [System.StringComparison]::OrdinalIgnoreCase))) {
        throw "Refusing to touch a path outside the repository: $p"
    }
}

& $Python -c "import PyInstaller, sys; print('PyInstaller', PyInstaller.__version__, '/ Python', sys.version.split()[0])"
if ($LASTEXITCODE -ne 0) { throw "PyInstaller is not available for '$Python'. Run: $Python -m pip install pyinstaller" }

if (Test-Path $PyInstallerWork) { Remove-Item -Recurse -Force $PyInstallerWork }
if (Test-Path $Release) { Remove-Item -Recurse -Force $Release }
# Never ship generated metadata/caches: egg-info is produced by editable/pip builds
# and its PKG-INFO embeds a snapshot of README.md. Clean the working tree first.
$generated = Get-ChildItem -Path $Root -Recurse -Directory -Force -ErrorAction SilentlyContinue |
    Where-Object {
        $_.FullName -notmatch '\\(build|dist|\.git)\\' -and
        ($_.Name -in @("__pycache__", ".pytest_cache", ".mypy_cache") -or $_.Name -like "*.egg-info")
    }
foreach ($item in $generated) { Remove-Item -Recurse -Force $item.FullName }
New-Item -ItemType Directory -Force -Path $Dist, $PyInstallerWork, (Join-Path $PyInstallerWork "spec"), $Stage | Out-Null
foreach ($old in @((Join-Path $Dist "hanhua.exe"), (Join-Path $Dist "hanhua-gui.exe"), $Zip)) {
    if (Test-Path $old) { Remove-Item -Force $old }
}

$common = @(
    "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile",
    "--paths", "src", "--distpath", $Dist, "--workpath", $PyInstallerWork,
    "--specpath", (Join-Path $PyInstallerWork "spec"),
    "--collect-submodules", "hanhua"
)

Write-Host "== Building dist\hanhua.exe (console CLI) =="
& $Python @common "--console" "--name" "hanhua" (Join-Path $Root "packaging\pyinstaller\entry_cli.py")
if ($LASTEXITCODE -ne 0) { throw "PyInstaller CLI build failed" }

Write-Host "== Building dist\hanhua-gui.exe (windowed GUI) =="
& $Python @common "--windowed" "--name" "hanhua-gui" (Join-Path $Root "packaging\pyinstaller\entry_gui.py")
if ($LASTEXITCODE -ne 0) { throw "PyInstaller GUI build failed" }

foreach ($exe in @("hanhua.exe", "hanhua-gui.exe")) {
    $path = Join-Path $Dist $exe
    if (-not (Test-Path $path)) { throw "Missing built executable: $path" }
}

# ---- smoke tests -----------------------------------------------------------
Write-Host "== Smoke: hanhua.exe --version =="
& (Join-Path $Dist "hanhua.exe") --version
if ($LASTEXITCODE -ne 0) { throw "hanhua.exe --version failed" }

Write-Host "== Smoke: hanhua.exe doctor =="
& (Join-Path $Dist "hanhua.exe") doctor
if ($LASTEXITCODE -ne 0) { throw "hanhua.exe doctor failed" }

Write-Host "== Smoke: hanhua.exe discover examples --json =="
$discoverReport = Join-Path $Release "smoke-discover.json"
& (Join-Path $Dist "hanhua.exe") discover examples --json --output $discoverReport | Out-Null
if ($LASTEXITCODE -ne 0) { throw "hanhua.exe discover failed" }
$found = Get-Content -Raw -Encoding UTF8 $discoverReport | ConvertFrom-Json
if ($found.counts.total -lt 3) { throw "hanhua.exe discover found too few candidates: $($found.counts.total)" }
Write-Host ("discover candidates: " + $found.counts.total)

# GUI hidden self-check (windowed exe has no console; report is written to a file).
$guiCheck = Join-Path $Release "gui-selfcheck.json"
Write-Host "== Smoke: hanhua-gui.exe --self-check =="
$guiArgs = '--self-check --self-check-output "' + $guiCheck + '"'
$guiProc = Start-Process -FilePath (Join-Path $Dist "hanhua-gui.exe") -ArgumentList $guiArgs -WindowStyle Hidden -Wait -PassThru
if ($guiProc.ExitCode -ne 0) { throw "hanhua-gui.exe --self-check failed (exit $($guiProc.ExitCode))" }
if (-not (Test-Path $guiCheck)) { throw "GUI self-check report missing: $guiCheck" }
$guiResult = Get-Content -Raw -Encoding UTF8 $guiCheck | ConvertFrom-Json
if (-not $guiResult.ok) { throw "GUI self-check did not pass: $($guiResult.errors -join '; ')" }
Write-Host ("GUI self-check ok (ui_built=" + $guiResult.ui_built + ", formats=" + (($guiResult.formats.PSObject.Properties.Name) -join ",") + ")")

# ---- pure-Python wheel -----------------------------------------------------
Write-Host "== Building wheel =="
& $Python -m pip wheel . --no-deps -w $Dist
if ($LASTEXITCODE -ne 0) { throw "wheel build failed" }
$wheel = Get-ChildItem (Join-Path $Dist "hanhua_everything-2.0.0-*.whl") | Select-Object -First 1
if (-not $wheel) { throw "wheel not found in dist\" }

# ---- stage portable release ------------------------------------------------
Write-Host "== Staging portable release =="
Copy-Item -Path (Join-Path $Dist "hanhua.exe") -Destination $Stage
Copy-Item -Path (Join-Path $Dist "hanhua-gui.exe") -Destination $Stage

# Docs, source, tests, examples and scripts travel together so every README link
# resolves inside the extracted folder (and the GPL source is right there).
foreach ($file in @(
    "README.md", "QUICKSTART.md", "LICENSE", "NOTICE.md", "SUPPORT.md", "CHANGELOG.md",
    "CONTRIBUTING.md", "SECURITY.md", "pyproject.toml", ".gitignore", ".gitattributes"
)) {
    $src = Join-Path $Root $file
    if (-not (Test-Path $src)) { throw "Missing release file: $src" }
    Copy-Item -Path $src -Destination $Stage
}
foreach ($dir in @("src", "tests", "scripts", "examples", "docs", "packaging")) {
    $src = Join-Path $Root $dir
    if (-not (Test-Path $src)) { throw "Missing release directory: $src" }
    Copy-Item -Recurse -Path $src -Destination (Join-Path $Stage $dir)
}
# Strip caches and generated bytecode from the staged copy.
Get-ChildItem -Path $Stage -Recurse -Directory -Force |
    Where-Object { $_.Name -in @("__pycache__", ".pytest_cache", ".mypy_cache") -or $_.Name -like "*.egg-info" } |
    Remove-Item -Recurse -Force
Get-ChildItem -Path $Stage -Recurse -File -Force -Include "*.pyc", "*.pyo" |
    Remove-Item -Force

# ---- zip -------------------------------------------------------------------
Write-Host "== Creating zip =="
if (Test-Path $Zip) { Remove-Item -Force $Zip }
Compress-Archive -Path (Join-Path $Stage "*") -DestinationPath $Zip -CompressionLevel Optimal

# ---- hashes ----------------------------------------------------------------
$artifacts = @(
    (Join-Path $Dist "hanhua.exe"),
    (Join-Path $Dist "hanhua-gui.exe"),
    $Zip,
    $wheel.FullName
)
$lines = foreach ($file in $artifacts) {
    $hash = (Get-FileHash -Algorithm SHA256 -Path $file).Hash.ToLowerInvariant()
    "{0}  {1}" -f $hash, (Split-Path $file -Leaf)
}
$lines | Set-Content -Path (Join-Path $Dist "SHA256SUMS.txt") -Encoding ASCII

# pip/setuptools may create src\*.egg-info during the wheel build; keep the working
# tree clean so `git status` and whole-repo audits see no generated metadata.
$generatedAfter = Get-ChildItem -Path $Root -Recurse -Directory -Force -ErrorAction SilentlyContinue |
    Where-Object {
        $_.FullName -notmatch '\\(build|dist|\.git)\\' -and
        ($_.Name -in @("__pycache__", ".pytest_cache", ".mypy_cache") -or $_.Name -like "*.egg-info")
    }
foreach ($item in $generatedAfter) { Remove-Item -Recurse -Force $item.FullName }

Write-Host "== Done: dist\ =="
Get-ChildItem $Dist -File | Sort-Object Name | ForEach-Object {
    "{0,12}  {1}" -f $_.Length, $_.Name
}
exit 0
