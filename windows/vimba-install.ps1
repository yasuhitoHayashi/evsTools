# Official Vimba X download/installer and USB-only driver preparation.
$EvsVimbaPage='https://www.alliedvision.com/de/protected-downloads/download/19'

function Get-EvsVimbaAgreement([string]$Html) {
    $form=[regex]::Match($Html,'(?is)<form\b(?=[^>]*id="Form_AgreementForm")([^>]*)>(.*?)</form>')
    if (-not $form.Success) { throw '公式サイトのダウンロード形式が変わりました。公式ページから取得したVimba Xを選択してください。' }
    $action=[regex]::Match($form.Groups[1].Value,'action="([^"]+)"').Groups[1].Value
    $uri=New-Object Uri ([Uri]$EvsVimbaPage),$action
    if ($uri.Scheme -ne 'https' -or $uri.Host -ne 'www.alliedvision.com' -or $uri.AbsolutePath -notmatch '/protected-downloads/AgreementForm$') { throw '公式の送信先を確認できませんでした。' }
    $body=@{ Agree='1'; action_submitAgreement='Download' }
    foreach ($name in @('ID','SecurityID')) {
        $input=[regex]::Match($form.Groups[2].Value,('(?is)<input\b(?=[^>]*name="'+$name+'")[^>]*value="([^"]+)"'))
        if (-not $input.Success) { throw '公式ダウンロードの確認情報が見つかりません。' }
        $body[$name]=[Net.WebUtility]::HtmlDecode($input.Groups[1].Value)
    }
    if ($body.ID -ne '19') { throw 'Windows版Vimba Xのダウンロード識別子が一致しません。' }
    return [pscustomobject]@{ Uri=$uri.AbsoluteUri; Body=$body }
}

function Assert-EvsVimbaInstaller([string]$Path) {
    $signature=Get-AuthenticodeSignature -LiteralPath $Path
    if ($signature.Status -ne 'Valid' -or $null -eq $signature.SignerCertificate -or $signature.SignerCertificate.Subject -notmatch '(^|,\s*)CN=Allied\s*Vision[^,]*(,|$)') {
        throw 'Allied Visionの有効な署名を確認できないため、インストーラーの実行を停止しました。'
    }
}

function Get-EvsVimbaInstaller([bool]$TermsAccepted) {
    if (-not $TermsAccepted) { throw 'Vimba Xの利用条件への同意が必要です。' }
    $folder=Join-Path $EvsLocal 'downloads'
    New-Item -ItemType Directory -Force -Path $folder | Out-Null
    $file=Join-Path $folder 'VimbaX-Official-Win64.exe'
    if (Test-Path -LiteralPath $file) { Assert-EvsVimbaInstaller $file; return $file }
    [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12
    Write-Host 'Vimba Xをメーカー公式サイトから取得しています。'
    $page=Invoke-WebRequest -UseBasicParsing -Uri $EvsVimbaPage -SessionVariable vimbaSession
    $agreement=Get-EvsVimbaAgreement $page.Content
    $partial=Join-Path $folder 'VimbaX-Official-Win64.partial.exe'
    # Submit the manufacturer's own agreement only after the user opts in.
    Invoke-WebRequest -UseBasicParsing -Uri $agreement.Uri -Method Post -Body $agreement.Body -WebSession $vimbaSession -OutFile $partial
    Assert-EvsVimbaInstaller $partial
    Move-Item -LiteralPath $partial -Destination $file -Force
    $digest=(Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash
    [IO.File]::WriteAllText((Join-Path $folder 'VimbaX-Official-Win64.sha256'),$digest)
    return $file
}

function Get-EvsUsbDriverInfs([string]$Root) {
    foreach ($file in @(Get-ChildItem -LiteralPath $Root -Filter '*.inf' -File -Recurse -ErrorAction SilentlyContinue)) {
        $text=[IO.File]::ReadAllText($file.FullName)
        # Scope to Allied Vision USB hardware. Never select a GigE network filter.
        if ($text -match 'Allied\s*Vision' -and $text -match 'USB\\VID_[0-9A-Fa-f]{4}' -and $text -notmatch '(?im)^\s*Class\s*=\s*"?Net"?\s*$') { $file.FullName }
    }
}

function Invoke-EvsVimbaAdmin([string]$Installer='') {
    $helper=Join-Path $PSScriptRoot 'vimba-admin.ps1'
    $arguments='-NoLogo -NoProfile -ExecutionPolicy Bypass -File "'+$helper+'"'
    if ($Installer) { Assert-EvsVimbaInstaller $Installer; $arguments+=' -Installer "'+$Installer+'"' }
    try { $p=Start-Process -FilePath (Join-Path $PSHOME 'powershell.exe') -ArgumentList $arguments -Verb RunAs -Wait -PassThru }
    catch { throw 'Vimba X導入のWindowsの許可が得られなかったか、導入処理を起動できませんでした。' }
    if ($p.ExitCode -eq 3010) { return $true }
    if ($p.ExitCode -ne 0) { throw 'Vimba XまたはUSBドライバーの導入に失敗しました。logs\vimba-install-latest.txtを確認してください。' }
    return $false
}

function Install-EvsVimba($Settings, [bool]$Console=$false, [bool]$ForceDrivers=$false) {
    Find-EvsVimba $Settings | ForEach-Object { Write-Host $_ }
    $receiptPath=Join-Path $EvsLocal 'vimba-install-result.json'
    if (-not $ForceDrivers -and $Settings.vimbaRoot -and (Test-Path -LiteralPath $receiptPath)) {
        $receipt=Get-Content -Raw -LiteralPath $receiptPath -Encoding UTF8 | ConvertFrom-Json
        if ($receipt.sdkRoot -eq $Settings.vimbaRoot -and $receipt.usbDriverStatus -eq 'driver-package-prepared') { return $false }
    }
    Add-Type -AssemblyName System.Windows.Forms
    $message="Vimba XとAllied Vision USBカメラ用ドライバーの準備を行います。`r`nUSBフレームカメラを接続し、他のカメラ用Viewerを閉じてください。`r`n未接続でも準備できますが、接続後の確認が必要です。"
    $installer=''
    if (-not $Settings.vimbaRoot) {
        if ($Console) {
            Write-Host $message
            Write-Host $EvsVimbaPage
            if ((Read-Host 'メーカーの利用条件を確認し、同意してVimba Xを取得・導入しますか？ [y/N]') -notmatch '^[yY]$') { return $false }
        } else {
            [Windows.Forms.MessageBox]::Show('メーカーの利用条件をブラウザーで開きます。確認後、セットアップの確認画面へ戻ってください。','Vimba Xの利用条件') | Out-Null
            Start-Process $EvsVimbaPage
            $answer=[Windows.Forms.MessageBox]::Show($message+"`r`n`r`nメーカーの利用条件を確認・同意し、取得と自動導入を開始しますか？",'Vimba Xの自動導入',[Windows.Forms.MessageBoxButtons]::YesNo)
            if ($answer -ne [Windows.Forms.DialogResult]::Yes) { return $false }
        }
        try { $installer=Get-EvsVimbaInstaller $true }
        catch {
            Write-Host $_.Exception.Message -ForegroundColor Yellow
            if ($Console) { throw }
            [Windows.Forms.MessageBox]::Show('自動取得できませんでした。公式ページからWindows版をダウンロードし、次の画面でそのファイルを選んでください。','Vimba Xのファイル選択') | Out-Null
            Start-Process $EvsVimbaPage
            $dialog=New-Object Windows.Forms.OpenFileDialog
            $dialog.Title='公式サイトから取得したVimba Xのインストーラーを選択'
            $dialog.Filter='Vimba X installer|VimbaX*.exe'
            try { if ($dialog.ShowDialog() -ne [Windows.Forms.DialogResult]::OK) { return $false }; $installer=$dialog.FileName }
            finally { $dialog.Dispose() }
            Assert-EvsVimbaInstaller $installer
        }
    } else {
        if ($Console) {
            Write-Host $message
            if ((Read-Host '導入済みVimba XのUSBドライバーを準備しますか？ [y/N]') -notmatch '^[yY]$') { return $false }
        } elseif ([Windows.Forms.MessageBox]::Show($message,'USBドライバーの準備',[Windows.Forms.MessageBoxButtons]::OKCancel) -ne [Windows.Forms.DialogResult]::OK) { return $false }
    }
    Save-EvsSettings $Settings
    $restart=Invoke-EvsVimbaAdmin $installer
    $updated=Read-EvsSettings
    $Settings.vimbaRoot=$updated.vimbaRoot
    $Settings.vmbpyWheel=$updated.vmbpyWheel
    Find-EvsVimba $Settings | ForEach-Object { Write-Host $_ }
    return $restart
}
