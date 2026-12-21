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
# Pin the CPU build so every Windows package includes the local inference engine.
$LlamaVersion = 'b13171'
$LlamaDirectory = Join-Path $ProjectRoot 'tools\llama.cpp\win-cpu'
$LlamaServer = Join-Path $LlamaDirectory 'llama-server.exe'
if (-not (Test-Path $LlamaServer)) {
    New-Item -ItemType Directory -Force -Path $LlamaDirectory | Out-Null
    $LlamaArchive = Join-Path $env:TEMP "llama-$LlamaVersion-win-cpu-x64.zip"
    $LlamaUrl = "https://github.com/ggml-org/llama.cpp/releases/download/$LlamaVersion/llama-$LlamaVersion-bin-win-cpu-x64.zip"
    Invoke-WebRequest -Uri $LlamaUrl -OutFile $LlamaArchive
    $ExpectedHash = '5d91f747a77f5418ba825ec7f6b7a51c31fdbada720a51ad6ba3c3982525fbef'
    $ActualHash = (Get-FileHash -Path $LlamaArchive -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($ActualHash -ne $ExpectedHash) { throw 'llama.cpp archive SHA256 mismatch.' }
    $LlamaExtract = Join-Path $env:TEMP "llama-$LlamaVersion-win-cpu-x64"
    if (Test-Path $LlamaExtract) { Remove-Item -Recurse -Force $LlamaExtract }
    Expand-Archive -Path $LlamaArchive -DestinationPath $LlamaExtract -Force
    $ExtractedServer = Get-ChildItem -Path $LlamaExtract -Filter 'llama-server.exe' -Recurse | Select-Object -First 1
    if (-not $ExtractedServer) { throw 'llama-server.exe was not found in the official archive.' }
    Copy-Item -Path (Join-Path $ExtractedServer.DirectoryName '*') -Destination $LlamaDirectory -Recurse -Force
}
$LlamaServer = Join-Path $LlamaDirectory 'llama-server.exe'
if (-not (Test-Path $LlamaServer)) { throw 'llama-server.exe is required to build the Windows package.' }

# Fetch the exact Qwen3 GGUF when it is not already present and verify its hash.
$ModelDirectory = Join-Path $ProjectRoot 'models\qwen3-0.6b'
$ModelPath = Join-Path $ModelDirectory 'Qwen3-0.6B-Q4_K_M.gguf'
$ModelUrl = 'https://huggingface.co/unsloth/Qwen3-0.6B-GGUF/resolve/main/Qwen3-0.6B-Q4_K_M.gguf'
$ExpectedModelHash = 'ac2d97712095a558e31573f62f466a3f9d93990898b0ec79d7c974c1780d524a'
New-Item -ItemType Directory -Force -Path $ModelDirectory | Out-Null
if (-not (Test-Path $ModelPath)) { Invoke-WebRequest -Uri $ModelUrl -OutFile $ModelPath }
$ActualModelHash = (Get-FileHash -Path $ModelPath -Algorithm SHA256).Hash.ToLowerInvariant()
if ($ActualModelHash -ne $ExpectedModelHash) { throw 'Qwen3 GGUF SHA256 mismatch.' }
$LlamaBinaryArgs = @()
# Ship the inference server and its DLL dependencies only. The other llama.cpp
# command-line tools are not used by the desktop app and only inflate the ZIP.
$LlamaBinaryArgs += @('--add-binary', "$($LlamaServer);.")
Get-ChildItem -Path $LlamaDirectory -File | Where-Object { $_.Extension -eq '.dll' } | ForEach-Object {
    $LlamaBinaryArgs += @('--add-binary', "$($_.FullName);.")
}
$OutputDirectory = Join-Path $ProjectRoot 'dist\windows-alpha'
if (Test-Path $OutputDirectory) { Remove-Item -Recurse -Force $OutputDirectory }
New-Item -ItemType Directory -Force -Path $OutputDirectory | Out-Null
& $Python -m PyInstaller --noconfirm --clean --windowed --name 'Kairos Bar Synapse 0.1.7a1 ALPHA' --icon (Join-Path $ProjectRoot 'assets\kairos_bar_synapse.ico') --distpath $OutputDirectory --workpath (Join-Path $ProjectRoot 'build\windows-alpha') --add-data "$($ProjectRoot)\kairos_bar\assets;kairos_bar\assets" --add-data "$($ProjectRoot)\kairos_bar\data\holy_touch;kairos_bar\data\holy_touch" --add-data "$($ProjectRoot)\kairos_bar\interface\qt\styles;kairos_bar\interface\qt\styles" --add-data "$($ProjectRoot)\models;models" --paths $ProjectRoot --exclude-module PySide6.Qt3DAnimation --exclude-module PySide6.Qt3DCore --exclude-module PySide6.Qt3DExtras --exclude-module PySide6.Qt3DInput --exclude-module PySide6.Qt3DLogic --exclude-module PySide6.Qt3DRender --exclude-module PySide6.QtBluetooth --exclude-module PySide6.QtCharts --exclude-module PySide6.QtDataVisualization --exclude-module PySide6.QtGraphs --exclude-module PySide6.QtLocation --exclude-module PySide6.QtMultimedia --exclude-module PySide6.QtMultimediaWidgets --exclude-module PySide6.QtNetworkAuth --exclude-module PySide6.QtNfc --exclude-module PySide6.QtPositioning --exclude-module PySide6.QtRemoteObjects --exclude-module PySide6.QtSensors --exclude-module PySide6.QtSerialBus --exclude-module PySide6.QtSerialPort --exclude-module PySide6.QtSql --exclude-module PySide6.QtTest --exclude-module PySide6.QtTextToSpeech --exclude-module PySide6.QtVirtualKeyboard --add-binary $QWindowsBinary --add-binary $WindowsStyleBinary --add-binary $SvgIconBinary --add-binary $SvgImageBinary @LlamaBinaryArgs --hidden-import PySide6.QtSvg --hidden-import PySide6.QtWebEngineCore --hidden-import PySide6.QtWebEngineWidgets --hidden-import PySide6.QtWebChannel (Join-Path $ProjectRoot 'tools\windows\run_alpha.py')
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed to build the Windows alpha.' }

$AppDirectory = Join-Path $OutputDirectory 'Kairos Bar Synapse 0.1.7a1 ALPHA'
$LicenseDirectory = Join-Path $AppDirectory 'licenses'
New-Item -ItemType Directory -Force -Path $LicenseDirectory | Out-Null
Copy-Item (Join-Path $ProjectRoot 'LICENSE') $AppDirectory
Copy-Item (Join-Path $ProjectRoot 'THIRD_PARTY_NOTICES.md') $AppDirectory
Copy-Item (Join-Path $ProjectRoot 'docs\release-notes-windows-0.1.7a1.md') $AppDirectory
Copy-Item (Join-Path $ProjectRoot 'tools\llama.cpp\win-cpu\LICENSE-llama.cpp') $LicenseDirectory
Copy-Item (Join-Path $ProjectRoot 'tools\llama.cpp\win-cpu\LICENSE-LLVM-OpenMP') $LicenseDirectory
Copy-Item (Join-Path $ProjectRoot 'models\qwen3-0.6b\LICENSE-Qwen3.txt') $LicenseDirectory
Write-Host "Windows KBS alpha build created under: $OutputDirectory"
