# Windows x64, CPython 3.14. Run .\build.ps1 -Install for a fresh checkout.
[CmdletBinding()]
param(
    [switch]$Install,
    [switch]$CheckOnly,
    [switch]$PortableFolder,
    [string]$BuildFolder = 'build-cache',
    [string]$OutputFolder = 'release'
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
Push-Location -LiteralPath $PSScriptRoot
try {
    $python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    if ($Install -and !(Test-Path -LiteralPath $python -PathType Leaf)) {
        & py -3.14 -m venv .venv
        if ($LASTEXITCODE) { throw 'Cannot create the Python 3.14 virtual environment.' }
    }
    if (!(Test-Path -LiteralPath $python -PathType Leaf)) {
        throw 'Virtual environment missing. Run .\build.ps1 -Install with Python 3.14 x64.'
    }
    & $python -c "import struct,sys; sys.exit(int(sys.version_info[:2] != (3,14) or struct.calcsize('P') != 8))"
    if ($LASTEXITCODE) { throw 'Expected a 64-bit Python 3.14 virtual environment.' }
    if ($Install) {
        & $python -m pip install --disable-pip-version-check --only-binary=:all: -r requirements.txt
        if ($LASTEXITCODE) { throw 'Cannot install the locked build dependencies.' }
    }
    & $python -m pip check
    if ($LASTEXITCODE) { throw 'Check your installed dependencies.' }
    & $python -B -X utf8 collect_licenses.py
    if ($LASTEXITCODE) { throw 'Cannot collect notices.' }
    & $python -B -c "from importlib.resources import files; from PySide6 import QtCore,QtGui,QtWidgets; from compression import zstd; import httpx,lmfpd,numpy,certifi; assert files(lmfpd).joinpath('templates.json').is_file()"
    if ($LASTEXITCODE) { throw 'Required runtime components are missing.' }

    $data = [ordered]@{
        'bank/data.bin' = 'bank'
        'bank/check.json' = 'bank'
        'visual_template.html' = '.'
        'motion_template.html' = '.'
        'reference/animation-library.bin' = 'reference'
        'reference/animation-previews' = 'reference/animation-previews'
        'animation-preview/index.html' = 'animation-preview'
        'demo/pelican-a.svg' = 'demo'
        'demo/pelican-b.svg' = 'demo'
        'sentinel.ico' = '.'
        'tokenizer_bank.json' = '.'
        'LICENSE-Dubias.txt' = '.'
        'licenses' = 'licenses'
    }
    foreach ($resource in (@('app.py') + @($data.Keys))) {
        if (!(Test-Path -LiteralPath $resource)) { throw "Missing resource: $resource" }
    }
    if ($CheckOnly) {
        Write-Host 'Build prerequisites verified.'
        return
    }
    $format = if ($PortableFolder) { '--onedir' } else { '--onefile' }
    $options = @(
        '--noconfirm', '--clean', '--noupx', $format, '--windowed',
        '--name', 'CodexSentinel', '--icon', 'sentinel.ico',
        '--distpath', $OutputFolder, '--workpath', $BuildFolder,
        '--collect-data', 'lmfpd', '--collect-data', 'certifi'
    )
    foreach ($entry in $data.GetEnumerator()) {
        $options += @('--add-data', ('{0}:{1}' -f $entry.Key, $entry.Value))
    }
    foreach ($module in @(
        'PySide6.QtCore', 'PySide6.QtGui', 'PySide6.QtWidgets', 'compression.zstd',
        'lmfpd', 'numpy', 'httpx', 'socksio', 'anyio._backends._asyncio',
        'ssl', '_ssl', 'encodings.gb18030', 'encodings.gbk', 'encodings.cp950'
    )) {
        $options += @('--hidden-import', $module)
    }
    # Keep platform plugins, image formats, translations and TLS dependencies.
    foreach ($qtAddon in @(
        'QtConcurrent', 'QtDesigner', 'QtHelp', 'QtLabsStyleKit', 'QtOpenGLWidgets',
        'QtQml', 'QtQmlFeatures', 'QtQuick', 'QtQuickControls2', 'QtQuickTest',
        'QtQuickWidgets', 'QtSql', 'QtTest', 'QtUiTools', 'QtWebEngineCore',
        'QtWebEngineQuick', 'QtWebEngineWidgets', 'QtMultimedia', 'QtMultimediaWidgets'
    )) {
        $options += @('--exclude-module', "PySide6.$qtAddon")
    }
    & $python -X utf8 -m PyInstaller @options app.py
    if ($LASTEXITCODE) { throw 'PyInstaller build failed.' }
    if ($PortableFolder) {
        $dir = Join-Path $OutputFolder 'CodexSentinel'
        $bundled = Join-Path $dir '_internal'
        foreach ($resource in $data.Keys) {
            if (!(Test-Path -LiteralPath (Join-Path $bundled $resource))) { throw "Missing folder resource: $resource" }
        }
        if (!(Test-Path -LiteralPath (Join-Path $dir 'CodexSentinel.exe'))) { throw 'Missing executable.' }
        Write-Host "Built portable folder $dir"
        return
    }
    $output = Get-Item -LiteralPath (Join-Path $OutputFolder 'CodexSentinel.exe')
    $inspect = @'
from PyInstaller.archive.readers import CArchiveReader
from pathlib import Path
import sys
pkg = CArchiveReader(sys.argv[1])
archive = {k.replace(chr(92), "/") for k in pkg.toc}
required = {"bank/data.bin", "bank/check.json", "sentinel.ico", "tokenizer_bank.json",
            "LICENSE-Dubias.txt", "lmfpd/templates.json", "certifi/cacert.pem",
            "demo/pelican-a.svg","demo/pelican-b.svg","visual_template.html",
            "motion_template.html","animation-preview/index.html","reference/animation-library.bin"}
previews={p.as_posix() for p in Path("reference/animation-previews").glob("*.png")}
if len(previews)!=51: raise SystemExit('Reference preview count mismatch')
required.update(previews)
required.update(p.as_posix() for p in Path("licenses").rglob("*") if p.is_file())
if missing := required - archive:
    raise SystemExit("Missing EXE resources: " + ", ".join(sorted(missing)))
if not any(name.endswith("/qwindows.dll") for name in archive):
    raise SystemExit("Missing Qt Windows platform plugin.")
print(f"Verified {len(required)} bundled resources and Qt's Windows platform plugin.")
'@
    $inspect | & $python -B - $output.FullName
    if ($LASTEXITCODE) { throw 'The single-file archive failed verification.' }
    $digest = (Get-FileHash -LiteralPath $output.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
    Set-Content -LiteralPath (Join-Path $OutputFolder 'SHA256SUMS.txt') -Encoding ascii -Value "$digest  $($output.Name)"
    Write-Host ("Built {0} ({1:N1} MiB)" -f $output.FullName, ($output.Length / 1MB))
}
finally {
    Pop-Location
}
