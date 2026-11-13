Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$EvsRoot = Split-Path -Parent $PSScriptRoot
$EvsLocal = Join-Path $EvsRoot '.windows-local'
$EvsPython = Join-Path $EvsLocal 'venv\Scripts\python.exe'
$EvsUv = Join-Path $EvsLocal 'tools\uv.exe'
$EvsSettings = Join-Path $EvsLocal 'settings.json'
$EvsCaptureNativeOutput = $false
function Invoke-Checked {
    param([string]$File, [string[]]$Arguments, [string]$LogName='')
    if (-not $EvsCaptureNativeOutput -and -not $LogName) {
        & $File @Arguments
        if ($LASTEXITCODE -ne 0) { throw "Failed ($LASTEXITCODE): $File $($Arguments -join ' ')" }
        return
    }
    # Native child output can bypass Start-Transcript in Windows PowerShell 5.1.
    # Consume both streams explicitly, keep the exit code, and flush a dedicated log.
    $null = Get-Command $File -ErrorAction Stop
    $logs = Join-Path $EvsLocal 'logs'
    New-Item -ItemType Directory -Force -Path $logs | Out-Null
    if (-not $LogName) { $LogName = "native-$PID.txt" }
    if ([IO.Path]::GetFileName($LogName) -ne $LogName) { throw 'Invalid native log filename.' }
    $log = Join-Path $logs $LogName
    $stream = [IO.File]::Open($log, [IO.FileMode]::Append, [IO.FileAccess]::Write, [IO.FileShare]::ReadWrite)
    $writer = New-Object IO.StreamWriter($stream, (New-Object Text.UTF8Encoding($false)))
    $writer.AutoFlush = $true
    $oldPreference = $ErrorActionPreference
    $code = $null
    try {
        $writer.WriteLine(("`r`n=== {0} ===`r`n{1} {2}" -f (Get-Date).ToString('o'), $File, ($Arguments -join ' ')))
        # PS5.1 wraps stderr as ErrorRecord objects. stderr alone is not command failure.
        $ErrorActionPreference = 'Continue'
        & $File @Arguments 2>&1 | ForEach-Object {
            $line = $_.ToString()
            $writer.WriteLine($line)
            Write-Host $line
        }
        $code = $LASTEXITCODE
        $writer.WriteLine("Exit code: $code")
    } finally {
        $ErrorActionPreference = $oldPreference
        $writer.Dispose()
    }
    if ($null -eq $code -or $code -ne 0) { throw "Failed ($code): $File $($Arguments -join ' ')`nDetailed log: $log" }
}

function Read-EvsSettings {
    if (Test-Path -LiteralPath $EvsSettings) { return Get-Content -Raw -LiteralPath $EvsSettings -Encoding UTF8 | ConvertFrom-Json }
    return Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot 'settings.example.json') -Encoding UTF8 | ConvertFrom-Json
}
function Save-EvsSettings($Settings) {
    New-Item -ItemType Directory -Force -Path $EvsLocal | Out-Null
    $text = $Settings | ConvertTo-Json -Depth 8
    [IO.File]::WriteAllText($EvsSettings, $text, (New-Object Text.UTF8Encoding($false)))
}
function Initialize-EvsEnvironment {
    foreach ($name in @('PYTHONHOME','PYTHONPATH','PYTHONUSERBASE','VIRTUAL_ENV','CONDA_PREFIX','CONDA_DEFAULT_ENV','CMAKE_PREFIX_PATH','CMAKE_TOOLCHAIN_FILE','CPATH','CPLUS_INCLUDE_PATH','LIBRARY_PATH','PKG_CONFIG_PATH','MV_HAL_PLUGIN_PATH','HDF5_PLUGIN_PATH','METAVISION_SDK_DIR','OPENEB_ROOT','GIT_DIR','GIT_WORK_TREE','GIT_INDEX_FILE','GIT_CONFIG','GIT_CONFIG_COUNT','GIT_CONFIG_PARAMETERS','PKG_CONFIG','VCPKG_KEEP_ENV_VARS','VCPKG_ROOT','VCPKG_OVERLAY_PORTS','VCPKG_OVERLAY_TRIPLETS','VCPKG_CHAINLOAD_TOOLCHAIN_FILE','VCPKG_DEFAULT_TRIPLET','VCPKG_DEFAULT_HOST_TRIPLET','VCPKG_FEATURE_FLAGS','VCPKG_BINARY_SOURCES','VCPKG_ASSET_SOURCES','X_VCPKG_ASSET_SOURCES','VCPKG_REGISTRIES_CACHE','X_VCPKG_REGISTRIES_CACHE','VCPKG_FORCE_SYSTEM_BINARIES','VCPKG_FORCE_DOWNLOADED_BINARIES')) { Remove-Item "Env:$name" -ErrorAction SilentlyContinue }
    $env:PYTHONNOUSERSITE = '1'
    $env:PYTHONUTF8 = '1'
    $env:PYTHONUNBUFFERED = '1'
    $env:UV_CACHE_DIR = Join-Path $EvsLocal 'cache\uv'
    $env:UV_PYTHON_INSTALL_DIR = Join-Path $EvsLocal 'python'
    $env:UV_PYTHON_BIN_DIR = Join-Path $EvsLocal 'tools'
    $env:UV_NO_CONFIG = '1'
    $env:EVSTOOLS_WINDOWS_RUNTIME = '1'
}
function Initialize-EvsPython {
    New-Item -ItemType Directory -Force -Path (Join-Path $EvsLocal 'tools') | Out-Null
    if (-not (Test-Path -LiteralPath $EvsUv)) {
        $archive = Join-Path $EvsRoot 'windows\vendor\uv-x86_64-pc-windows-msvc.zip'
        $expected = '0cdc5b38fe5a8168ed6a25814f5ba43c21d313dd3187314fccb37b7cec46e021'
        if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant() -ne $expected) { throw 'uv archive checksum does not match.' }
        Expand-Archive -LiteralPath $archive -DestinationPath (Join-Path $EvsLocal 'tools') -Force
    }
    if (-not (Test-Path -LiteralPath $EvsPython)) {
        # uv manages Python privately; no global Python, PATH or registry changes.
        Invoke-Checked $EvsUv @('python','install','3.11','--no-registry','--no-bin')
        Invoke-Checked $EvsUv @('venv','--managed-python','--python','3.11',(Join-Path $EvsLocal 'venv'))
    }
    $wheelhouse = Join-Path $EvsRoot 'windows\wheels'
    Invoke-Checked $EvsUv @('pip','install','--python',$EvsPython,'--no-index','--find-links',$wheelhouse,'--require-hashes','-r',(Join-Path $PSScriptRoot 'requirements.lock.txt'))
}
function Find-EvsSdk($Settings) {
    if ($Settings.sdkRoot -and (Test-Path -LiteralPath $Settings.sdkRoot)) { return }
    $localSdk = Join-Path $EvsLocal 'openeb-install'
    foreach ($candidate in @($localSdk, (Join-Path $env:ProgramFiles 'Prophesee'))) {
        if (Test-Path -LiteralPath (Join-Path $candidate 'lib\python3\site-packages')) { $Settings.sdkRoot=$candidate; return }
    }
}
function Find-EvsVimbaRoot([string]$Current='') {
    $candidates=@()
    if ($Current) { $candidates += $Current }
    $base=Join-Path $env:ProgramFiles 'Allied Vision'
    if (Test-Path -LiteralPath $base) {
        $candidates += @(Get-ChildItem -LiteralPath $base -Directory | Where-Object { $_.Name -match '^Vimba\s*X' } | Sort-Object LastWriteTime -Descending | ForEach-Object { $_.FullName })
    }
    foreach ($candidate in $candidates) {
        if (-not (Test-Path -LiteralPath $candidate)) { continue }
        if (@(Get-ChildItem -LiteralPath $candidate -Filter 'VmbC.dll' -File -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1).Count -gt 0) { return $candidate }
    }
    return ''
}
function Find-EvsVimba($Settings) {
    $Settings.vimbaRoot=Find-EvsVimbaRoot $Settings.vimbaRoot
    if ($Settings.vmbpyWheel -and -not (Test-Path -LiteralPath $Settings.vmbpyWheel)) { $Settings.vmbpyWheel='' }
    if (-not $Settings.vmbpyWheel) {
        $folders = @()
        if ($Settings.vimbaRoot) { $folders += $Settings.vimbaRoot }
        if ($env:PUBLIC) { $folders += (Join-Path $env:PUBLIC 'Documents\Allied Vision\Vimba X') }
        foreach ($folder in $folders) {
            if (Test-Path -LiteralPath $folder) {
                $wheels = @(Get-ChildItem -LiteralPath $folder -Filter 'vmbpy-*.whl' -File -Recurse)
                if ($wheels.Count -eq 1) { $Settings.vmbpyWheel=$wheels[0].FullName; break }
            }
        }
    }
    if ($Settings.vmbpyWheel) {
        if (-not (Test-Path -LiteralPath $Settings.vmbpyWheel)) { throw 'Configured VmbPy wheel was not found.' }
        Invoke-Checked $EvsUv @('pip','install','--python',$EvsPython,'--no-deps',$Settings.vmbpyWheel)
    }
}
