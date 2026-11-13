param([string]$Installer='')
. (Join-Path $PSScriptRoot 'common.ps1')
. (Join-Path $PSScriptRoot 'setup-common.ps1')
. (Join-Path $PSScriptRoot 'vimba-install.ps1')
$transcribing=$false
$code=0
try {
    $principal=New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
    if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Windowsの管理者の許可が必要です。' }
    $logs=Join-Path $EvsLocal 'logs'
    New-Item -ItemType Directory -Force -Path $logs | Out-Null
    Start-Transcript -Path (Join-Path $logs 'vimba-install-latest.txt') -Force | Out-Null
    $transcribing=$true
    if ($Installer) {
        Assert-EvsVimbaInstaller $Installer
        Write-Host 'Vimba Xの自動インストールを実行しています。'
        $p=Start-Process -FilePath $Installer -ArgumentList '/S' -Wait -PassThru
        if ($p.ExitCode -in @(3010,1641)) { Save-EvsRestartRequirement; $code=3010 }
        elseif ($p.ExitCode -ne 0) { throw "Vimba X installer failed: $($p.ExitCode)" }
    }
    # Detect native files without installing Python packages while elevated.
    $settings=Read-EvsSettings
    $root=Find-EvsVimbaRoot $settings.vimbaRoot
    if (-not $root) {
        if ($code -eq 3010) { Write-Host '再起動後にVimba Xを再検出します。' }
        else { throw 'Vimba Xの導入先を検出できません。Configure-SDKs.cmdで指定してください。' }
    } else {
        $settings.vimbaRoot=$root
        Save-EvsSettings $settings
        $infs=@(Get-EvsUsbDriverInfs $root)
        # Some SDK installers keep INF packages only in the Windows driver store.
        if (Get-Command Get-WindowsDriver -ErrorAction SilentlyContinue) {
            foreach ($driver in @(Get-WindowsDriver -Online | Where-Object { $_.ProviderName -match 'Allied\s*Vision' })) {
                if (Test-Path -LiteralPath $driver.OriginalFileName) { $infs += @(Get-EvsUsbDriverInfs (Split-Path -Parent $driver.OriginalFileName)) }
            }
        }
        $infs=@($infs | Sort-Object -Unique)
        $driverStatus='not-confirmed'
        foreach ($inf in $infs) {
            Write-Host "USBドライバーを準備しています: $inf"
            $previousPreference=$ErrorActionPreference
            try {
                $ErrorActionPreference='Continue'
                $output=& (Join-Path $env:SystemRoot 'System32\pnputil.exe') /add-driver $inf /install 2>&1
                $result=$LASTEXITCODE
            } finally { $ErrorActionPreference=$previousPreference }
            $output | ForEach-Object { Write-Host $_ }
            if ($result -eq 3010) { Save-EvsRestartRequirement; $code=3010 }
            elseif ($result -ne 0) { throw "USB driver preparation failed: $result" }
            $driverStatus='driver-package-prepared'
        }
        if ($infs.Count -eq 0) { Write-Host 'SDK内にUSB用INFが見つかりませんでした。カメラ接続後の検出で確認します。' }
        [IO.File]::WriteAllText((Join-Path $EvsLocal 'vimba-install-result.json'), (@{sdkRoot=$root;usbDriverStatus=$driverStatus;usbInfCount=$infs.Count;restartRequired=($code -eq 3010)} | ConvertTo-Json))
    }
} catch { Write-Host $_.Exception.Message -ForegroundColor Red; $code=1 }
finally { if ($transcribing) { Stop-Transcript | Out-Null } }
exit $code
