# Build only into .windows-local. No global SDK install or environment changes.
. (Join-Path $PSScriptRoot 'common.ps1')
. (Join-Path $PSScriptRoot 'setup-common.ps1')
$EvsCaptureNativeOutput=$true
Initialize-EvsEnvironment
Use-EvsPrivateGit
. (Join-Path $PSScriptRoot 'pkgconfig.ps1')
Use-EvsPkgConfig
if (-not (Test-Path -LiteralPath $EvsPython)) { throw 'Run Setup-Windows.cmd first.' }
if ($EvsRoot -match '[^\x20-\x7e]' -or $EvsRoot.Length -gt 70) { throw 'SDK build requires a short ASCII path, such as C:\evsTools. Move the folder before setup.' }
$toolStatus=Get-EvsBuildToolsStatus
if (-not ($toolStatus.CppReady -and $toolStatus.WindowsSdkReady -and $toolStatus.EnglishReady)) { throw 'C++開発ツール・Windows 11 SDK・英語パックが必要です。Setup-Windows.cmdを開くと自動で準備します。' }
$vsPath=$toolStatus.Path
$drive=Get-PSDrive -Name ([IO.Path]::GetPathRoot($EvsRoot).TrimEnd([char[]]':\')) -ErrorAction SilentlyContinue
if ($drive -and $drive.Free -lt 40GB) { throw 'At least 40 GB free disk space is required for the first SDK build.' }
# Refuse to change an SDK while camera services are active.
foreach ($port in @(5050,5001,5002,5003,5004)) {
    if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) { throw 'Close evsTools before building the SDK.' }
}
$logs=Join-Path $EvsLocal 'logs'
New-Item -ItemType Directory -Force -Path $logs | Out-Null
$transcribing=$false
try {
    Start-Transcript -Path (Join-Path $logs 'openeb-build-latest.txt') -Force | Out-Null
    $transcribing=$true
    $source=Join-Path $EvsLocal 'openeb-source'
    $vcpkg=Join-Path $EvsLocal 'vcpkg'
    $sdk=Join-Path $EvsLocal 'openeb-install'
    $build=Join-Path $EvsLocal 'openeb-build'
    $complete=Join-Path $sdk '.evstools-build-complete.json'
    if (Test-Path -LiteralPath $complete) { Remove-Item -LiteralPath $complete }
    $sourceArchive=Join-Path $PSScriptRoot 'vendor\openeb-5.2.0-evstools-source.zip'
    $manifest=Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot 'vendor\artifacts.json') -Encoding UTF8 | ConvertFrom-Json
    Write-Host 'OpenEBと依存ライブラリーの配布ファイルを検証しています。'
    foreach ($name in @('openeb-5.2.0-evstools-source.zip','vcpkg-fba75d0.zip')) {
        $file=Join-Path $PSScriptRoot "vendor\$name"
        if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant() -ne $manifest.$name) { throw "Checksum mismatch: $name" }
    }
    # Completion stamps are written only after extraction succeeds. Reruns repair a partial extraction.
    $sourceStamp=Join-Path $source '.evstools-source-sha256'
    if (-not (Test-Path -LiteralPath $sourceStamp) -or (Get-Content -Raw -LiteralPath $sourceStamp).Trim() -ne $manifest.'openeb-5.2.0-evstools-source.zip') {
        Write-Host 'OpenEBのソースを展開しています。初回は時間がかかります。'
        Expand-Archive -LiteralPath $sourceArchive -DestinationPath $source -Force
        [IO.File]::WriteAllText($sourceStamp, $manifest.'openeb-5.2.0-evstools-source.zip')
    }
    Write-Host 'OpenEBソースの準備ができました。'
    $vcpkgStamp=Join-Path $vcpkg '.evstools-source-sha256'
    if (-not (Test-Path -LiteralPath $vcpkgStamp) -or (Get-Content -Raw -LiteralPath $vcpkgStamp).Trim() -ne $manifest.'vcpkg-fba75d0.zip') {
        Write-Host '依存ライブラリーの管理ツールを展開しています。'
        $unpack=Join-Path $EvsLocal 'vcpkg-unpack'
        Expand-Archive -LiteralPath (Join-Path $PSScriptRoot 'vendor\vcpkg-fba75d0.zip') -DestinationPath $unpack -Force
        $folders=@(Get-ChildItem -LiteralPath $unpack -Directory)
        if ($folders.Count -ne 1) { throw 'Unexpected vcpkg archive layout.' }
        New-Item -ItemType Directory -Force -Path $vcpkg | Out-Null
        Get-ChildItem -LiteralPath $folders[0].FullName -Force | ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination $vcpkg -Recurse -Force }
        [IO.File]::WriteAllText($vcpkgStamp, $manifest.'vcpkg-fba75d0.zip')
        Remove-Item -LiteralPath $unpack -Recurse -Force
    }
    Write-Host '管理ツールのソースの準備ができました。'
    # Keep all build tool downloads/caches within this project as well.
    $env:VCPKG_DOWNLOADS=Join-Path $EvsLocal 'cache\vcpkg-downloads'
    $env:VCPKG_DEFAULT_BINARY_CACHE=Join-Path $EvsLocal 'cache\vcpkg-binaries'
    New-Item -ItemType Directory -Force -Path $env:VCPKG_DEFAULT_BINARY_CACHE | Out-Null
    $env:X_VCPKG_REGISTRIES_CACHE=Join-Path $EvsLocal 'cache\vcpkg-registries'
    New-Item -ItemType Directory -Force -Path $env:X_VCPKG_REGISTRIES_CACHE | Out-Null
    $env:VCPKG_BINARY_SOURCES='clear;files,'+$env:VCPKG_DEFAULT_BINARY_CACHE+',readwrite'
    $env:VCPKG_DISABLE_METRICS='1'
    $env:VCPKG_VISUAL_STUDIO_PATH=$vsPath
    $env:VCPKG_DEFAULT_TRIPLET='x64-windows'
    $env:VCPKG_ROOT=$vcpkg
    $env:PATH=(Join-Path $EvsLocal 'venv\Scripts')+';'+$env:PATH
    $settings=Read-EvsSettings
    $pythonBase=& $EvsPython -c 'import sys; print(sys.base_prefix)'
    if ($LASTEXITCODE -ne 0) { throw 'Cannot find the private Python installation.' }
    if (-not (Test-Path -LiteralPath (Join-Path $pythonBase 'libs\python311.lib'))) { throw 'Private Python is missing development headers/libraries.' }
    if (-not (Test-Path -LiteralPath (Join-Path $vcpkg 'vcpkg.exe'))) { Invoke-Checked (Join-Path $vcpkg 'bootstrap-vcpkg.bat') @('-disableMetrics') }
    Write-Host 'OpenEBで使用する依存ライブラリーを準備します（Boostの必要部分を指定）。'
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'vcpkg-openeb.json') -Destination (Join-Path $vcpkg 'vcpkg.json') -Force
    Push-Location $vcpkg
    try {
        Write-Host '依存ライブラリーを準備しています。詳しい出力は logs\vcpkg-install-latest.txt に保存します。'
        $overlay=Join-Path $PSScriptRoot 'overlays'
        Invoke-Checked (Join-Path $vcpkg 'vcpkg.exe') @('install','--triplet','x64-windows','--x-install-root',(Join-Path $vcpkg 'installed'),('--overlay-ports='+$overlay),'--disable-metrics') 'vcpkg-install-latest.txt'
    }
    finally { Pop-Location }
    Write-Host '依存ライブラリーの準備が完了しました。OpenEB本体を構築します。'
    $cmake=Join-Path $EvsLocal 'venv\Scripts\cmake.exe'
    $configureArguments=@('-S',$source,'-B',$build,'-G','Visual Studio 17 2022','-A','x64',
            '-DCMAKE_BUILD_TYPE=Release',('-DCMAKE_GENERATOR_INSTANCE='+$vsPath),('-DCMAKE_TOOLCHAIN_FILE='+$source+'\cmake\toolchains\vcpkg.cmake'),
            ('-DVCPKG_DIRECTORY='+$vcpkg),'-DVCPKG_MANIFEST_MODE=OFF',
            ('-DCMAKE_INSTALL_PREFIX='+$sdk),('-DPYTHON3_SITE_PACKAGES='+$sdk+'\lib\python3\site-packages'),
            ('-DPython3_EXECUTABLE='+$EvsPython),('-DPython3_ROOT_DIR='+$pythonBase),
            '-DPython3_FIND_REGISTRY=NEVER','-DCOMPILE_PYTHON3_BINDINGS=ON','-DBUILD_TESTING=OFF','-DBUILD_SAMPLES=ON')
    Invoke-Checked $cmake $configureArguments
    Invoke-Checked $cmake @('--build',$build,'--config','Release','--parallel','4')
    Invoke-Checked $cmake @('--install',$build,'--config','Release')
    $settings.sdkRoot=$sdk
    Save-EvsSettings $settings
    # Only mark an SDK complete after loading the installed native modules.
    Invoke-Checked $EvsPython @((Join-Path $PSScriptRoot 'run.py'),'check')
    $report=Get-Content -Raw -LiteralPath (Join-Path $logs 'check-latest.json') -Encoding UTF8 | ConvertFrom-Json
    $ready=Get-EvsSetupReadiness $report $false
    if (-not $ready.SoftwareReady) { throw ('OpenEB構築後の読み込み確認に失敗しました: '+($ready.Pending -join ', ')) }
    [IO.File]::WriteAllText((Join-Path $sdk '.evstools-build-complete.json'), ('{"version":"5.2.0-evstools","native_import_verified":true}'))
    Write-Host 'OpenEBの構築と読み込み確認が完了しました。'
} finally { if ($transcribing) { Stop-Transcript | Out-Null } }
