param([ValidateSet('Setup','Start','Check','Configure','BuildSdk')][string]$Action='Start')
. (Join-Path $PSScriptRoot 'common.ps1')
try {
    if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT -or -not [Environment]::Is64BitOperatingSystem -or $env:PROCESSOR_ARCHITECTURE -eq 'ARM64') { throw 'This package requires Windows 11 x64.' }
    if ($Action -eq 'Setup') {
        & (Join-Path $PSScriptRoot 'setup.ps1')
        exit $LASTEXITCODE
    }
    Initialize-EvsEnvironment
    if (-not (Test-Path -LiteralPath $EvsPython)) { Initialize-EvsPython }
    $settings = Read-EvsSettings
    Find-EvsSdk $settings
    if ($Action -eq 'Configure') {
        Add-Type -AssemblyName System.Windows.Forms
        foreach ($item in @(@('sdkRoot','OpenEB / Metavision SDKのフォルダ（キャンセルで現在の設定を維持）'), @('vimbaRoot','Vimba Xのフォルダ（キャンセルで現在の設定を維持）'))) {
            $dialog=New-Object System.Windows.Forms.FolderBrowserDialog
            $dialog.Description=$item[1]
            if ($settings.($item[0])) { $dialog.SelectedPath=$settings.($item[0]) }
            if ($dialog.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { $settings.($item[0])=$dialog.SelectedPath }
            $dialog.Dispose()
        }
        $dialog=New-Object System.Windows.Forms.OpenFileDialog
        $dialog.Title='Vimba Xに付属するVmbPyのwhlを選択（自動検出する場合はキャンセル）'
        $dialog.Filter='VmbPy wheel|vmbpy-*.whl'
        if ($dialog.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { $settings.vmbpyWheel=$dialog.FileName }
        $dialog.Dispose()
    }
    if ($Action -in @('Configure','BuildSdk')) { Find-EvsVimba $settings; Save-EvsSettings $settings }
    if ($Action -eq 'BuildSdk') {
        Invoke-Checked (Join-Path $PSHOME 'powershell.exe') @('-NoLogo','-NoProfile','-ExecutionPolicy','Bypass','-File',(Join-Path $PSScriptRoot 'build-openeb.ps1'))
        $settings=Read-EvsSettings
    }
    if ($Action -in @('Check','Configure','BuildSdk')) {
        $arguments=@((Join-Path $PSScriptRoot 'run.py'),'check')
        if ($Action -eq 'Check') { $arguments+='--cameras' }
        Invoke-Checked $EvsPython $arguments
        Write-Host 'SDK・ドライバーの未準備項目はREADME-Windows.htmlを確認してください。'
        exit 0
    }
    Invoke-Checked $EvsPython @((Join-Path $PSScriptRoot 'run.py'),'start')
} catch {
    Write-Host "`n$($_.Exception.Message)" -ForegroundColor Red
    Write-Host '手順: README-Windows.html / 設定: .windows-local\settings.json'
    exit 1
}
