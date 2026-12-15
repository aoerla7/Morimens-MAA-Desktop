# -*- mode: python ; coding: utf-8 -*-
# Use tools/setup_env.ps1 before building.
from pathlib import Path
sdk = Path(SPECPATH) / 'vendor/maa510'
assert (sdk / 'maa/bin/MaaWin32ControlUnit.dll').is_file()
datas = [('DISCLAIMER.md', '.'), ('templates_mumu', 'templates_mumu'),
         ('templates_steam', 'templates_steam'), (str(sdk / 'maa/bin'), 'maa/bin'),
         (str(sdk / 'maafw-5.10.0.dist-info/licenses'), 'licenses/MaaFw'),
         (str(sdk / 'StrEnum-0.4.15.dist-info/LICENSE'), 'licenses/StrEnum')]


a = Analysis(
    ['autofarm_gui.pyw'],
    pathex=[str(sdk.resolve())],
    binaries=[],
    datas=datas,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['matplotlib', 'scipy', 'pandas', 'PyQt5', 'PySide2', 'pytest'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='MorimensFarm',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,  # Preserve SDK DLL fingerprints across build machines.
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    uac_admin=False,  # 普通权限入口；首次确认一次后由管理员计划任务启动
    icon=['app_icon.ico'],
)
