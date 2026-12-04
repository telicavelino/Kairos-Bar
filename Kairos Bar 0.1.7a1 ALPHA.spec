# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['tools/windows/run_alpha.py'],
    pathex=['.'],
    binaries=[('C:/KairosPython312/Lib/site-packages/PySide6/plugins/platforms/qwindows.dll', 'PySide6/plugins/platforms'), ('C:/KairosPython312/Lib/site-packages/PySide6/plugins/styles/qmodernwindowsstyle.dll', 'PySide6/plugins/styles'), ('C:/KairosPython312/Lib/site-packages/PySide6/plugins/iconengines/qsvgicon.dll', 'PySide6/plugins/iconengines'), ('C:/KairosPython312/Lib/site-packages/PySide6/plugins/imageformats/qsvg.dll', 'PySide6/plugins/imageformats')],
    datas=[('kairos_bar/assets', 'kairos_bar/assets'), ('kairos_bar/data/holy_touch', 'kairos_bar/data/holy_touch'), ('kairos_bar/interface/qt/styles', 'kairos_bar/interface/qt/styles')],
    hiddenimports=['PySide6.QtSvg'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='Kairos Bar 0.1.7a1 ALPHA',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['assets/kairos_bar.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='Kairos Bar 0.1.7a1 ALPHA',
)
