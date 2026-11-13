# Run on any PowerShell host. No SDK, installers, registry or camera access.
. (Join-Path $PSScriptRoot 'common.ps1')
$testRoot=Join-Path ([IO.Path]::GetTempPath()) ('evstools-ps-'+[Guid]::NewGuid().ToString('N'))
$EvsLocal=Join-Path $testRoot 'private folder'
$EvsSettings=Join-Path $EvsLocal 'settings.json'
$env:ProgramFiles=Join-Path $testRoot 'Program Files'
$env:PUBLIC=Join-Path $testRoot 'Public'
try {
    New-Item -ItemType Directory -Force -Path $EvsLocal | Out-Null
    $settings=Read-EvsSettings
    $settings.sdkRoot='C:\SDK with spaces'
    Save-EvsSettings $settings
    $roundtrip=Read-EvsSettings
    if ($roundtrip.sdkRoot -ne 'C:\SDK with spaces') { throw 'Settings roundtrip failed' }
    $bytes=[IO.File]::ReadAllBytes($EvsSettings)
    if ($bytes[0] -eq 0xef) { throw 'Unexpected UTF8 BOM in JSON' }
    $sdk=Join-Path $EvsLocal 'openeb-install'
    New-Item -ItemType Directory -Force -Path (Join-Path $sdk 'lib\python3\site-packages') | Out-Null
    $settings.sdkRoot=''
    Find-EvsSdk $settings
    if ($settings.sdkRoot -ne $sdk) { throw 'Private SDK autodetection failed' }
    $vimba=Join-Path $env:ProgramFiles 'Allied Vision\Vimba X'
    New-Item -ItemType Directory -Force -Path $vimba | Out-Null
    [IO.File]::WriteAllText((Join-Path $vimba 'VmbC.dll'),'fixture')
    [IO.File]::WriteAllText((Join-Path $vimba 'vmbpy-1.0.4-py3-none-any.whl'),'test')
    $script:installArguments=@()
    function Invoke-Checked { param([string]$File,[string[]]$Arguments) $script:installArguments=$Arguments }
    Find-EvsVimba $settings
    if ($settings.vimbaRoot -ne $vimba) { throw 'Vimba detection failed' }
    if ($script:installArguments[-1] -ne $settings.vmbpyWheel) { throw 'Wheel path was not passed as one argument' }
    Write-Host 'PowerShell settings, SDK and Vimba detection: 3 checks passed'
} finally {
    Remove-Item -LiteralPath $testRoot -Recurse -Force -ErrorAction SilentlyContinue
}
