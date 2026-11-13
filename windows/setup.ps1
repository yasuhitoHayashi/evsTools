param([switch]$Console, [switch]$EvsOnly)
. (Join-Path $PSScriptRoot 'common.ps1')
. (Join-Path $PSScriptRoot 'setup-common.ps1')
. (Join-Path $PSScriptRoot 'vimba-install.ps1')
$transcribing = $false
$lock = $null
$frameRequired = -not $EvsOnly
$exitCode = 1
$previous = $null
try {
    if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT -or -not [Environment]::Is64BitOperatingSystem -or $env:PROCESSOR_ARCHITECTURE -eq 'ARM64') { throw 'Windows 11 x64用のセットアップです。' }
    if ([Environment]::OSVersion.Version.Build -lt 22000) { throw 'Windows 11が必要です。' }
    if ($EvsRoot -match '[^\x20-\x7e]' -or $EvsRoot.Length -gt 70) { throw '展開したフォルダーを C:\evsTools など短い半角英数字の場所に置き、もう一度Setup-Windows.cmdを開いてください。' }
    $volume = Get-Volume -DriveLetter ([IO.Path]::GetPathRoot($EvsRoot).Substring(0,1))
    if ($volume.FileSystemType -ne 'NTFS') { throw '内蔵のNTFSドライブ（例: C:\evsTools）に展開してください。' }
    New-Item -ItemType Directory -Force -Path $EvsLocal | Out-Null
    # A file handle prevents two setups from modifying the same private environment.
    try { $lock = [IO.File]::Open((Join-Path $EvsLocal 'setup.lock'), 'OpenOrCreate', 'ReadWrite', 'None') }
    catch { throw '別のセットアップが実行中です。完了を待ってください。' }
    foreach ($port in @(5050,5001,5002,5003,5004)) {
        if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) { throw 'evsToolsを終了してからセットアップを開いてください。' }
    }
    $statePath = Join-Path $EvsLocal 'setup-state.json'
    if (Test-Path -LiteralPath $statePath) {
        $previous = Get-Content -Raw -LiteralPath $statePath -Encoding UTF8 | ConvertFrom-Json
        if (-not $EvsOnly) { $frameRequired = [bool]$previous.frameRequired }
    }
    if (-not $Console) {
        $options = Show-EvsSetupOptions $frameRequired
        if ($null -eq $options) { exit 0 }
        $frameRequired = $options.FrameRequired
    } else {
        Write-Host '不足する開発ツールの導入、長いパスの有効化、専用環境の構築を実行します。'
        if ((Read-Host '開始しますか？ [y/N]') -notmatch '^[yY]$') { exit 0 }
    }
    $logs = Join-Path $EvsLocal 'logs'
    New-Item -ItemType Directory -Force -Path $logs | Out-Null
    Start-Transcript -Path (Join-Path $logs 'setup-latest.txt') -Force | Out-Null
    $transcribing = $true
    Initialize-EvsEnvironment
    $restartPath = Join-Path $EvsLocal 'restart-required.json'
    if (Test-Path -LiteralPath $restartPath) {
        $restart = Get-Content -Raw -LiteralPath $restartPath -Encoding UTF8 | ConvertFrom-Json
        $bootTime = (Get-CimInstance Win32_OperatingSystem).LastBootUpTime.ToUniversalTime().ToString('o')
        if (-not (Test-EvsRestartSatisfied $restart $bootTime)) {
            Write-Host '前回の準備を反映するため、先にWindowsを再起動してください。' -ForegroundColor Yellow
            if (-not $Console) { [Windows.Forms.MessageBox]::Show('先にWindowsを再起動してから、同じSetup-Windows.cmdを開いてください。','再起動待ち') | Out-Null }
            exit 3010
        }
        Remove-Item -LiteralPath $restartPath
    }
    Save-EvsSetupState 'checking-prerequisites' $frameRequired
    Write-Host '[1/5] Windowsと開発ツールを確認しています。'
    $settings = Read-EvsSettings
    # New installations use a private SDK; no automatic selection of a shared SDK.
    $sdkReady = Test-EvsPrivateSdkComplete $settings
    if (-not $sdkReady -and $volume.SizeRemaining -lt 40GB) { throw '初回の構築には40GB以上の空き容量が必要です。' }
    $tools = Get-EvsBuildToolsStatus
    $plan = Get-EvsSetupPlan $sdkReady $tools.CppReady $tools.WindowsSdkReady $tools.EnglishReady (Test-EvsLongPaths)
    if (Invoke-EvsAdminPrerequisites $plan) {
        Save-EvsSetupState 'restart-required' $frameRequired
        Write-Host 'Windowsを再起動してから、同じSetup-Windows.cmdを開いてください。準備済みの項目は再利用します。' -ForegroundColor Yellow
        if (-not $Console) { [Windows.Forms.MessageBox]::Show('Windowsを再起動してから、同じSetup-Windows.cmdを開いてください。自動で再起動は行いません。','evsTools：再起動が必要です') | Out-Null }
        exit 3010
    }
    if ($plan.BuildSdk) {
        $tools = Get-EvsBuildToolsStatus
        if (-not ($tools.CppReady -and $tools.WindowsSdkReady -and $tools.EnglishReady)) { throw 'C++開発ツール、Windows 11 SDK、英語パックの準備が揃っていません。logs\prerequisites-latest.txtを確認してください。' }
    }
    Write-Host '[2/5] 専用Pythonとアプリを準備しています。'
    Save-EvsSetupState 'preparing-python' $frameRequired
    Initialize-EvsPython
    Save-EvsSettings $settings
    Write-Host '[3/5] 専用OpenEBを準備しています。初回は時間がかかります。'
    Save-EvsSetupState 'building-openeb' $frameRequired
    if ($plan.BuildSdk) {
        Invoke-Checked (Join-Path $PSHOME 'powershell.exe') @('-NoLogo','-NoProfile','-ExecutionPolicy','Bypass','-File',(Join-Path $PSScriptRoot 'build-openeb.ps1'))
        $settings = Read-EvsSettings
    }
    Write-Host '[4/5] カメラ用ソフトを確認しています。'
    Save-EvsSetupState 'checking-camera-software' $frameRequired
    if ($frameRequired) {
        if (Install-EvsVimba $settings ([bool]$Console)) {
            Save-EvsSetupState 'restart-required' $frameRequired
            Write-Host 'Vimba X・USBドライバーの準備を反映するため、Windowsを再起動して同じセットアップを開いてください。'
            if (-not $Console) { [Windows.Forms.MessageBox]::Show('Windowsを再起動してから、同じSetup-Windows.cmdを開いてください。','Vimba X：再起動が必要です') | Out-Null }
            exit 3010
        }
    } else { Find-EvsVimba $settings }
    if ($frameRequired -and $settings.vimbaRoot -and -not $settings.vmbpyWheel -and -not $Console) {
        $dialog = New-Object Windows.Forms.OpenFileDialog
        $dialog.Title = 'Vimba Xに付属するVmbPyのwhlを選択（後で準備する場合はキャンセル）'
        $dialog.Filter = 'VmbPy wheel|vmbpy-*.whl'
        $dialog.InitialDirectory = $settings.vimbaRoot
        if ($dialog.ShowDialog() -eq [Windows.Forms.DialogResult]::OK) { $settings.vmbpyWheel = $dialog.FileName; Find-EvsVimba $settings }
        $dialog.Dispose()
    }
    Save-EvsSettings $settings
    Write-Host '[5/5] SDKとカメラを診断しています。'
    Save-EvsSetupState 'diagnosing' $frameRequired
    Invoke-Checked $EvsPython @((Join-Path $PSScriptRoot 'run.py'),'check','--cameras')
    $report = Get-Content -Raw -LiteralPath (Join-Path $logs 'check-latest.json') -Encoding UTF8 | ConvertFrom-Json
    $readiness = Get-EvsSetupReadiness $report $frameRequired
    if (-not $readiness.SoftwareReady) {
        $message = '未準備: ' + ($readiness.Pending -join ', ') + "`r`nConfigure-SDKs.cmdまたはメーカーの手順で準備し、同じセットアップを開いてください。"
        Save-EvsSetupState 'software-pending' $frameRequired $message
        Write-Host $message -ForegroundColor Yellow
        if (-not $Console) { [Windows.Forms.MessageBox]::Show($message,'evsTools：準備が必要です') | Out-Null }
        $exitCode = 2
    } else {
        $message = 'アプリとSDKの準備ができました。evsTools.cmdから起動できます。'
        if (-not $readiness.CamerasConnected) { $message += "`r`nカメラはまだ検出できていません。カメラ接続とUSBドライバーを確認し、Check-Windows.cmdを開いてください。" }
        else { $message += "`r`nカメラを検出しました。最初に短い録画・停止・再生を確認してください。" }
        Save-EvsSetupState 'software-ready' $frameRequired $message
        Write-Host $message -ForegroundColor Green
        if (-not $Console) { [Windows.Forms.MessageBox]::Show($message,'evsTools：アプリの準備完了') | Out-Null }
        $exitCode = 0
    }
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    if ($null -ne $lock) { Save-EvsSetupState 'failed' $frameRequired $_.Exception.Message }
    Write-Host '記録: .windows-local\logs\setup-latest.txt / prerequisites-latest.txt / openeb-build-latest.txt'
    $exitCode = 1
} finally {
    if ($transcribing) { Stop-Transcript | Out-Null }
    if ($null -ne $lock) { $lock.Dispose() }
}
exit $exitCode
