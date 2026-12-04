$ErrorActionPreference = 'Stop'
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
Set-Location $ProjectRoot
$Python = Join-Path $ProjectRoot '.venv-win\Scripts\python.exe'
if (-not (Test-Path $Python)) { py -3.12 -m venv .venv-win }
& $Python -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw 'Could not upgrade pip in .venv-win.' }
& $Python -m pip uninstall -y PySide6 PySide6_Addons PySide6_Pdf PySide6_WebEngine
& $Python -m pip install -e '.[windows]'
if ($LASTEXITCODE -ne 0) { throw 'Could not install the Windows alpha dependencies.' }
$PySidePlugins = Join-Path $ProjectRoot '.venv-win\Lib\site-packages\PySide6\plugins'
$QWindowsBinary = (Join-Path $PySidePlugins 'platforms\qwindows.dll') + ';PySide6\plugins\platforms'
$WindowsStyleBinary = (Join-Path $PySidePlugins 'styles\qmodernwindowsstyle.dll') + ';PySide6\plugins\styles'
$SvgIconBinary = (Join-Path $PySidePlugins 'iconengines\qsvgicon.dll') + ';PySide6\plugins\iconengines'
$SvgImageBinary = (Join-Path $PySidePlugins 'imageformats\qsvg.dll') + ';PySide6\plugins\imageformats'
foreach ($Plugin in @($QWindowsBinary, $WindowsStyleBinary, $SvgIconBinary, $SvgImageBinary)) { if (-not (Test-Path $Plugin.Split(';')[0])) { throw "Required Qt plugin not found: $($Plugin.Split(';')[0])" } }
$OutputDirectory = Join-Path $ProjectRoot 'dist\windows-alpha'
if (Test-Path $OutputDirectory) { Remove-Item -Recurse -Force $OutputDirectory }
New-Item -ItemType Directory -Force -Path $OutputDirectory | Out-Null
& $Python -m PyInstaller --noconfirm --clean --windowed --name 'Kairos Bar 0.1.7a1 ALPHA' --icon (Join-Path $ProjectRoot 'assets\kairos_bar.ico') --distpath $OutputDirectory --workpath (Join-Path $ProjectRoot 'build\windows-alpha') --add-data "$($ProjectRoot)\kairos_bar\assets;kairos_bar\assets" --add-data "$($ProjectRoot)\kairos_bar\data\holy_touch;kairos_bar\data\holy_touch" --paths $ProjectRoot --add-binary $QWindowsBinary --add-binary $WindowsStyleBinary --add-binary $SvgIconBinary --add-binary $SvgImageBinary --hidden-import PySide6.QtSvg (Join-Path $ProjectRoot 'tools\windows\run_alpha.py')
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed to build the Windows alpha.' }
Write-Host "Windows alpha build created under: $OutputDirectory"
