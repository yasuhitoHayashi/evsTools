Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Get-EvsSetupPlan {
    param([bool]$SdkReady, [bool]$CppReady, [bool]$WindowsSdkReady,
          [bool]$EnglishReady, [bool]$LongPathsReady)
    return [pscustomobject]@{
        BuildSdk = -not $SdkReady
        InstallBuildTools = (-not $SdkReady) -and (-not ($CppReady -and $WindowsSdkReady -and $EnglishReady))
        EnableLongPaths = (-not $SdkReady) -and (-not $LongPathsReady)
    }
}

function Get-EvsBuildToolsStatus {
    $result = [pscustomobject]@{ CppReady=$false; WindowsSdkReady=$false; EnglishReady=$false; Path='' }
    $kits = Join-Path ${env:ProgramFiles(x86)} 'Windows Kits\10\Lib'
    if (Test-Path -LiteralPath $kits) {
        $result.WindowsSdkReady = @(Get-ChildItem -LiteralPath $kits -Directory | Where-Object {
            $_.Name -like '10.0.2*' -and (Test-Path -LiteralPath (Join-Path $_.FullName 'um\x64\kernel32.lib'))
        }).Count -gt 0
    }
    $vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
    if (-not (Test-Path -LiteralPath $vswhere)) { return $result }
    $paths = @(& $vswhere -version '[17.0,18.0)' -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath)
    if ($LASTEXITCODE -ne 0) { throw 'Visual Studioの検出に失敗しました。' }
    foreach ($path in $paths) {
        if (-not $path) { continue }
        $result.CppReady = $true
        $result.Path = $path
        $tools = Join-Path $path 'VC\Tools\MSVC'
        $versions = @(Get-ChildItem -LiteralPath $tools -Directory -ErrorAction SilentlyContinue | Sort-Object Name -Descending)
        # The default (newest) compiler needs its English diagnostics, not just an older toolset.
        if ($versions.Count -gt 0 -and (Test-Path -LiteralPath (Join-Path $versions[0].FullName 'bin\Hostx64\x64\1033\clui.dll'))) {
            $result.EnglishReady = $true
            return $result
        }
    }
    return $result
}

function Test-EvsLongPaths {
    $value = Get-ItemProperty -LiteralPath 'HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem' -Name LongPathsEnabled -ErrorAction SilentlyContinue
    return ($null -ne $value -and $value.LongPathsEnabled -eq 1)
}

function Test-EvsPrivateSdkComplete($Settings) {
    $sdk = Join-Path $EvsLocal 'openeb-install'
    if (-not $Settings.sdkRoot) { return $false }
    if ([IO.Path]::GetFullPath($Settings.sdkRoot).TrimEnd('\') -eq [IO.Path]::GetFullPath($sdk).TrimEnd('\')) {
        return Test-Path -LiteralPath (Join-Path $sdk '.evstools-build-complete.json')
    }
    # An explicitly configured external SDK is checked by the Python diagnosis later.
    return Test-Path -LiteralPath $Settings.sdkRoot
}

function Use-EvsPrivateGit {
    $git = Join-Path $EvsLocal 'tools\mingit'
    $archive = Join-Path $PSScriptRoot 'vendor\MinGit-2.56.1-64-bit.zip'
    $expected = '4a92850b6e917da4fd010669b614b55dccf5b0ec333a534cc4be4700dfefdafd'
    if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant() -ne $expected) { throw '同梱Gitの検証に失敗しました。ZIPを再取得してください。' }
    $marker = Join-Path $git '.evstools-version'
    if (-not (Test-Path -LiteralPath $marker) -or -not (Test-Path -LiteralPath (Join-Path $git 'cmd\git.exe')) -or (Get-Content -Raw -LiteralPath $marker).Trim() -ne $expected) {
        Expand-Archive -LiteralPath $archive -DestinationPath $git -Force
        [IO.File]::WriteAllText($marker, $expected)
    }
    $exe = Join-Path $git 'cmd\git.exe'
    if (-not (Test-Path -LiteralPath $exe)) { throw '専用Gitを展開できませんでした。' }
    $env:PATH = (Join-Path $git 'cmd') + ';' + $env:PATH
    $env:GIT_CONFIG_NOSYSTEM = '1'
    $env:GIT_CONFIG_GLOBAL = Join-Path $EvsLocal 'gitconfig'
    [IO.File]::WriteAllText($env:GIT_CONFIG_GLOBAL, "[core]`n    longpaths = true`n")
    Write-Host '専用Gitの準備ができました。'
}

function Get-EvsVisualStudioBootstrapper {
    $folder = Join-Path $EvsLocal 'downloads'
    New-Item -ItemType Directory -Force -Path $folder | Out-Null
    $file = Join-Path $folder 'vs_BuildTools.exe'
    if (-not (Test-Path -LiteralPath $file)) {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        $partial = Join-Path $folder 'vs_BuildTools.partial.exe'
        Invoke-WebRequest -UseBasicParsing -Uri 'https://aka.ms/vs/17/release/vs_BuildTools.exe' -OutFile $partial
        Assert-EvsMicrosoftSignature $partial
        Move-Item -LiteralPath $partial -Destination $file -Force
    }
    Assert-EvsMicrosoftSignature $file
    return $file
}

function Assert-EvsMicrosoftSignature([string]$File) {
    $signature = Get-AuthenticodeSignature -LiteralPath $File
    if ($signature.Status -ne 'Valid' -or $null -eq $signature.SignerCertificate -or $signature.SignerCertificate.Subject -notmatch '(^|,\s*)CN=Microsoft Corporation(,|$)') {
        throw 'Microsoftの有効な署名を確認できないため、開発ツールの実行を停止しました。'
    }
}

function Get-EvsInstallerOutcome([int]$Code) {
    if ($Code -eq 0) { return 'complete' }
    if ($Code -in @(3010,1641)) { return 'restart-required' }
    throw "開発ツールの導入が完了しませんでした（終了コード: $Code）。もう一度Setup-Windows.cmdを開いてください。"
}

function Invoke-EvsAdminPrerequisites($Plan) {
    if (-not ($Plan.InstallBuildTools -or $Plan.EnableLongPaths)) { return $false }
    if ($Plan.InstallBuildTools) { $null = Get-EvsVisualStudioBootstrapper }
    $helper = Join-Path $PSScriptRoot 'prerequisites-admin.ps1'
    $arguments = '-NoLogo -NoProfile -ExecutionPolicy Bypass -File "' + $helper + '"'
    if ($Plan.InstallBuildTools) { $arguments += ' -InstallBuildTools' }
    if ($Plan.EnableLongPaths) { $arguments += ' -EnableLongPaths' }
    Write-Host 'Windowsの許可画面が出たら、導入する内容を確認して「はい」を選んでください。'
    try {
        $process = Start-Process -FilePath (Join-Path $PSHOME 'powershell.exe') -ArgumentList $arguments -Verb RunAs -Wait -PassThru
    } catch { throw 'Windowsの許可が得られなかったか、開発ツールを起動できませんでした。セットアップは再実行できます。' }
    return (Get-EvsInstallerOutcome $process.ExitCode) -eq 'restart-required'
}

function Get-EvsSetupReadiness($Report, [bool]$FrameRequired) {
    $pending = @()
    $required = @('numpy','cv2','h5py','flask','yaml','metavision_hal','metavision_core.event_io','metavision_sdk_base','metavision_sdk_core','metavision_sdk_stream')
    if ($FrameRequired) { $required += 'vmbpy' }
    foreach ($name in $required) {
        $property = $Report.modules.PSObject.Properties[$name]
        if ($null -eq $property -or -not $property.Value.ok) { $pending += $name }
    }
    if (-not $Report.ffmpeg.ok) { $pending += 'FFmpeg' }
    $connected = $false
    $evs = $Report.PSObject.Properties['evs_cameras']
    $frame = $Report.PSObject.Properties['frame_cameras']
    if ($null -ne $evs -and $null -ne $evs.Value.PSObject.Properties['ids']) {
        $connected = @($evs.Value.ids).Count -gt 0
    }
    if ($FrameRequired) {
        $connected = $connected -and ($null -ne $frame) -and ($null -ne $frame.Value.PSObject.Properties['ids']) -and @($frame.Value.ids).Count -gt 0
    }
    return [pscustomobject]@{ SoftwareReady=($pending.Count -eq 0); CamerasConnected=$connected; Pending=$pending }
}

function Save-EvsSetupState([string]$Stage, [bool]$FrameRequired, [string]$Message='') {
    $state = [ordered]@{ stage=$Stage; frameRequired=$FrameRequired; message=$Message; updated=(Get-Date).ToString('o') }
    if ($Stage -eq 'restart-required') { $state.restartBootTime = (Get-CimInstance Win32_OperatingSystem).LastBootUpTime.ToUniversalTime().ToString('o') }
    [IO.File]::WriteAllText((Join-Path $EvsLocal 'setup-state.json'), ($state | ConvertTo-Json), (New-Object Text.UTF8Encoding($false)))
}

function Show-EvsSetupOptions([bool]$FrameDefault=$true) {
    Add-Type -AssemblyName System.Windows.Forms
    Add-Type -AssemblyName System.Drawing
    [Windows.Forms.Application]::EnableVisualStyles()
    $form = New-Object Windows.Forms.Form
    $form.Text = 'evsTools 初回セットアップ'
    $form.ClientSize = New-Object Drawing.Size(660,440)
    $form.StartPosition = 'CenterScreen'
    $form.FormBorderStyle = 'FixedDialog'
    $form.MaximizeBox = $false
    $form.Font = New-Object Drawing.Font('Yu Gothic UI',10)
    $text = New-Object Windows.Forms.Label
    $text.Location = New-Object Drawing.Point(22,18)
    $text.Size = New-Object Drawing.Size(615,280)
    $text.Text = "必要な準備を順番に実行します。`r`n`r`n・不足するVisual Studio 2022 C++開発ツールをMicrosoftから導入`r`n・必要な場合、Windowsの「長いパス」を有効化`r`n・専用Python、Git、OpenEBをこのフォルダー内に用意`r`n・SDKとカメラを診断`r`n`r`n40GB以上の空き容量とインターネット接続が必要です。`r`nWindowsの許可・メーカーの利用条件は、表示時に確認してください。`r`n再起動が必要な場合は案内後に停止し、同じファイルから続けられます。"
    $frame = New-Object Windows.Forms.CheckBox
    $frame.Location = New-Object Drawing.Point(25,315)
    $frame.Size = New-Object Drawing.Size(610,35)
    $frame.Text = 'BothView（フレームカメラ）も使う'
    $frame.Checked = $FrameDefault
    $start = New-Object Windows.Forms.Button
    $start.Text = 'セットアップ開始'
    $start.Location = New-Object Drawing.Point(345,380)
    $start.Size = New-Object Drawing.Size(165,36)
    $start.DialogResult = [Windows.Forms.DialogResult]::OK
    $cancel = New-Object Windows.Forms.Button
    $cancel.Text = 'キャンセル'
    $cancel.Location = New-Object Drawing.Point(525,380)
    $cancel.Size = New-Object Drawing.Size(110,36)
    $cancel.DialogResult = [Windows.Forms.DialogResult]::Cancel
    $form.Controls.AddRange(@($text,$frame,$start,$cancel))
    $form.AcceptButton = $start
    $form.CancelButton = $cancel
    try {
        if ($form.ShowDialog() -ne [Windows.Forms.DialogResult]::OK) { return $null }
        return [pscustomobject]@{ FrameRequired=$frame.Checked }
    } finally { $form.Dispose() }
}

function Test-EvsRestartSatisfied($Previous, [string]$BootTime) {
    $value = $Previous.PSObject.Properties['restartBootTime']
    return ($null -eq $value -or $value.Value -ne $BootTime)
}

function Save-EvsRestartRequirement {
    # Keep this separate from setup progress: an installer may fail after changing Windows.
    $record = @{ restartBootTime=(Get-CimInstance Win32_OperatingSystem).LastBootUpTime.ToUniversalTime().ToString('o') }
    [IO.File]::WriteAllText((Join-Path $EvsLocal 'restart-required.json'), ($record | ConvertTo-Json), (New-Object Text.UTF8Encoding($false)))
}
