# Windows PowerShell 5.1 / PowerShell 7. Only install into this project's environment.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
Push-Location -LiteralPath $root
try {
    if (-not (Test-Path -LiteralPath '.venv')) {
        py -3.14 -I -m venv .venv
        if ($LASTEXITCODE) { throw 'Creating .venv failed' }
    }
    & $python -I -c "import sys, pathlib, struct; sys.exit(0 if sys.prefix != sys.base_prefix and pathlib.Path(sys.prefix).resolve()==pathlib.Path('.venv').resolve() and sys.version_info[:2]==(3,14) and struct.calcsize('P')==8 else 1)"
    if ($LASTEXITCODE) { throw 'Expected a local 64-bit Python 3.14 venv' }
    & $python -I -m pip --isolated install --disable-pip-version-check --only-binary=:all: -r requirements-dev.txt
    if ($LASTEXITCODE) { throw 'Installing development dependencies failed' }
    if (-not (Test-Path -LiteralPath 'vendor/maa510')) {
        & $python -I -m pip --isolated install --disable-pip-version-check --only-binary=:all: --no-deps --target vendor/maa510 -r requirements-steam.txt
        if ($LASTEXITCODE) { throw 'Installing MaaFw failed' }
    }
    & $python -I -m pip check
    if ($LASTEXITCODE) { throw 'Dependency check failed' }
    & $python -I -B -X utf8 tools/check_env.py
    if ($LASTEXITCODE) { throw 'Environment check failed. See docs/BUILD.md' }
}
finally {
    Pop-Location
}
