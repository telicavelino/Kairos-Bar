# -*- mode: python ; coding: utf-8 -*-


from pathlib import Path

_llama_dir = Path('tools/llama.cpp/win-cpu')
_llama_binaries = [(str(item), 'bin') for item in _llama_dir.iterdir() if item.is_file() and item.suffix.lower() in {'.exe', '.dll'}]

a = Analysis(
    ['tools/windows/run_alpha.py'],
    pathex=['.'],
    binaries=_llama_binaries + [('C:/KairosPython312/Lib/site-packages/PySide6/plugins/platforms/qwindows.dll', 'PySide6/plugins/platforms'), ('C:/KairosPython312/Lib/site-packages/PySide6/plugins/styles/qmodernwindowsstyle.dll', 'PySide6/plugins/styles'), ('C:/KairosPython312/Lib/site-packages/PySide6/plugins/iconengines/qsvgicon.dll', 'PySide6/plugins/iconengines'), ('C:/KairosPython312/Lib/site-packages/PySide6/plugins/imageformats/qsvg.dll', 'PySide6/plugins/imageformats')],
    datas=[('kairos_bar/assets', 'kairos_bar/assets'), ('kairos_bar/data/holy_touch', 'kairos_bar/data/holy_touch'), ('kairos_bar/interface/qt/styles', 'kairos_bar/interface/qt/styles'), ('models', 'models')],
    hiddenimports=['PySide6.QtSvg', 'PySide6.QtWebEngineCore', 'PySide6.QtWebEngineWidgets'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['PySide6.Qt3DAnimation', 'PySide6.Qt3DCore', 'PySide6.Qt3DExtras', 'PySide6.Qt3DInput', 'PySide6.Qt3DLogic', 'PySide6.Qt3DRender', 'PySide6.QtBluetooth', 'PySide6.QtCharts', 'PySide6.QtDataVisualization', 'PySide6.QtGraphs', 'PySide6.QtLocation', 'PySide6.QtMultimedia', 'PySide6.QtMultimediaWidgets', 'PySide6.QtNetworkAuth', 'PySide6.QtNfc', 'PySide6.QtPositioning', 'PySide6.QtRemoteObjects', 'PySide6.QtSensors', 'PySide6.QtSerialBus', 'PySide6.QtSerialPort', 'PySide6.QtSql', 'PySide6.QtTest', 'PySide6.QtTextToSpeech', 'PySide6.QtVirtualKeyboard'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='Kairos Bar Synapse 0.1.7a1 ALPHA',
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
    icon=['assets/kairos_bar_synapse.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='Kairos Bar Synapse 0.1.7a1 ALPHA',
)
