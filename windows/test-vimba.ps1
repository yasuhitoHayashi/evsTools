. (Join-Path $PSScriptRoot 'common.ps1')
. (Join-Path $PSScriptRoot 'vimba-install.ps1')
$testRoot=Join-Path ([IO.Path]::GetTempPath()) ('evs-vimba-test-'+[Guid]::NewGuid().ToString('N'))
$EvsLocal=$testRoot
$env:ProgramFiles=Join-Path $testRoot 'Program Files'
$count=0
function Assert-Vimba([bool]$Value,[string]$Message) { if(-not $Value){throw $Message};$script:count++ }
$html='<form id="Form_AgreementForm" action="/de/protected-downloads/AgreementForm" method="POST"><input type="hidden" name="ID" value="19"><input type="hidden" name="SecurityID" value="test-token"></form>'
try {
    $form=Get-EvsVimbaAgreement $html
    Assert-Vimba ($form.Body.Agree -eq '1' -and $form.Body.ID -eq '19' -and $form.Body.SecurityID -eq 'test-token') 'Agreement parsing failed'
    foreach ($bad in @($html.Replace('/de/protected-downloads/AgreementForm','https://elsewhere.example/AgreementForm'),$html.Replace('value="19"','value="20"'),'<html>changed</html>')) {
        $blocked=$false;try {Get-EvsVimbaAgreement $bad | Out-Null}catch{$blocked=$true};Assert-Vimba $blocked 'Changed or foreign form must be rejected'
    }
    $blocked=$false;try {Get-EvsVimbaInstaller $false | Out-Null}catch{$blocked=$true};Assert-Vimba $blocked 'Download must require consent'
    $script:certificate=[pscustomobject]@{Status='Valid';SignerCertificate=[pscustomobject]@{Subject='CN=Allied Vision Technologies GmbH, O=Allied Vision Technologies GmbH'}}
    function Get-AuthenticodeSignature { param([string]$LiteralPath) return $script:certificate }
    Assert-EvsVimbaInstaller 'fixture.exe'
    $script:certificate.SignerCertificate.Subject='CN=Someone, O=Allied Vision'
    $blocked=$false;try {Assert-EvsVimbaInstaller 'fixture.exe'}catch{$blocked=$true};Assert-Vimba $blocked 'Wrong publisher must be rejected'
    $script:certificate.Status='NotSigned'
    $blocked=$false;try {Assert-EvsVimbaInstaller 'fixture.exe'}catch{$blocked=$true};Assert-Vimba $blocked 'Unsigned installer must be rejected'
    $driver=Join-Path $testRoot 'SDK';New-Item -ItemType Directory -Force -Path $driver | Out-Null
    [IO.File]::WriteAllText((Join-Path $driver 'usb.inf'),"[Version]`nProvider=%AV%`nClass=USBDevice`n[Strings]`nAV=Allied Vision Technologies GmbH`n[Models]`nCamera=Install,USB\VID_1AB2&PID_0001",[Text.Encoding]::Unicode)
    [IO.File]::WriteAllText((Join-Path $driver 'net.inf'),"Class=Net`nAllied Vision`nUSB\VID_1AB2")
    [IO.File]::WriteAllText((Join-Path $driver 'other.inf'),"Class=USBDevice`nOther Manufacturer`nUSB\VID_1234")
    $infs=@(Get-EvsUsbDriverInfs $driver)
    Assert-Vimba ($infs.Count -eq 1 -and $infs[0] -eq (Join-Path $driver 'usb.inf')) 'Only Allied Vision USB INF should be selected'
    [IO.File]::WriteAllText((Join-Path $driver 'VmbC.dll'),'fixture')
    Assert-Vimba ((Find-EvsVimbaRoot $driver) -eq $driver) 'Configured SDK not detected'
    Assert-Vimba ((Find-EvsVimbaRoot (Join-Path $testRoot 'missing')) -ne (Join-Path $testRoot 'missing')) 'Missing SDK should not be accepted'
    $script:certificate=[pscustomobject]@{Status='Valid';SignerCertificate=[pscustomobject]@{Subject='CN=Allied Vision Technologies GmbH, O=Allied Vision Technologies GmbH'}}
    $script:postSeen=$false
    function Invoke-WebRequest {
        param([switch]$UseBasicParsing,[string]$Uri,[string]$SessionVariable,[string]$Method,$Body,$WebSession,[string]$OutFile)
        if ($SessionVariable) { Set-Variable -Name $SessionVariable -Value 'fixture-session' -Scope 1; return [pscustomobject]@{Content=$html} }
        if ($Method -ne 'Post' -or $Body.Agree -ne '1' -or $WebSession -ne 'fixture-session') { throw 'Official agreement was not submitted with consent/session' }
        $script:postSeen=$true
        [IO.File]::WriteAllText($OutFile,'fixture installer; never executed')
    }
    $file=Get-EvsVimbaInstaller $true
    Assert-Vimba ($script:postSeen -and (Test-Path -LiteralPath $file)) 'Consented official download flow failed'
    Assert-Vimba (Test-Path -LiteralPath (Join-Path $testRoot 'downloads/VimbaX-Official-Win64.sha256')) 'Download digest was not recorded'
    $script:postSeen=$false
    $again=Get-EvsVimbaInstaller $true
    Assert-Vimba ($again -eq $file -and -not $script:postSeen) 'Validated cached installer should be reused'
    Write-Host "Vimba agreement, consent, publisher, USB INF and SDK detection: $count checks passed"
} finally { Remove-Item -LiteralPath $testRoot -Recurse -Force -ErrorAction SilentlyContinue }
