. (Join-Path $PSScriptRoot 'common.ps1')
. (Join-Path $PSScriptRoot 'setup-common.ps1')
. (Join-Path $PSScriptRoot 'vimba-install.ps1')
$lock=$null
try {
    if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT -or -not [Environment]::Is64BitOperatingSystem -or $env:PROCESSOR_ARCHITECTURE -eq 'ARM64' -or [Environment]::OSVersion.Version.Build -lt 22000) { throw 'Windows用の処理です。' }
    if (-not (Test-Path -LiteralPath $EvsPython)) { throw '先にSetup-Windows.cmdで専用Pythonを準備してください。' }
    try { $lock=[IO.File]::Open((Join-Path $EvsLocal 'setup.lock'),'OpenOrCreate','ReadWrite','None') }
    catch { throw 'セットアップが実行中です。完了・終了後に開いてください。' }
    $restartPath=Join-Path $EvsLocal 'restart-required.json'
    if (Test-Path -LiteralPath $restartPath) {
        $restart=Get-Content -Raw -LiteralPath $restartPath -Encoding UTF8 | ConvertFrom-Json
        $boot=(Get-CimInstance Win32_OperatingSystem).LastBootUpTime.ToUniversalTime().ToString('o')
        if (-not (Test-EvsRestartSatisfied $restart $boot)) { Write-Host '先にWindowsを再起動してから同じファイルを開いてください。'; exit 3010 }
        Remove-Item -LiteralPath $restartPath
    }
    foreach ($port in @(5050,5001,5002,5003,5004)) {
        if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) { throw 'evsToolsの録画を停止し、アプリを終了してから開いてください。' }
    }
    Initialize-EvsEnvironment
    $settings=Read-EvsSettings
    if (Install-EvsVimba $settings $false $true) {
        Add-Type -AssemblyName System.Windows.Forms
        [Windows.Forms.MessageBox]::Show('Windowsを再起動後、同じInstall-Vimba-Windows.cmdを開いて確認してください。','再起動が必要です') | Out-Null
        exit 3010
    }
    Save-EvsSettings $settings
    Invoke-Checked $EvsPython @((Join-Path $PSScriptRoot 'run.py'),'check','--cameras')
    Write-Host '診断結果を確認してください。カメラ未検出の場合は、接続とUSBドライバーの追加確認が必要です。'
} catch { Write-Host $_.Exception.Message -ForegroundColor Red; exit 1 }
finally { if ($null -ne $lock) { $lock.Dispose() } }
