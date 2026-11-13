# Only the shared Windows prerequisites run elevated. Camera services and builds do not.
param([switch]$InstallBuildTools, [switch]$EnableLongPaths)
. (Join-Path $PSScriptRoot 'common.ps1')
. (Join-Path $PSScriptRoot 'setup-common.ps1')
$exitCode = 0
$transcribing = $false
try {
    if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT) { throw 'Windows専用の処理です。' }
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object Security.Principal.WindowsPrincipal($identity)
    if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'この処理にはWindowsの管理者の許可が必要です。' }
    $logs = Join-Path $EvsLocal 'logs'
    New-Item -ItemType Directory -Force -Path $logs | Out-Null
    Start-Transcript -Path (Join-Path $logs 'prerequisites-latest.txt') -Force | Out-Null
    $transcribing = $true
    if ($EnableLongPaths -and -not (Test-EvsLongPaths)) {
        New-ItemProperty -LiteralPath 'HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem' -Name LongPathsEnabled -Value 1 -PropertyType DWord -Force | Out-Null
        Save-EvsRestartRequirement
        $exitCode = 3010
        Write-Host '長いパスを有効にしました。反映には再起動が必要です。'
    }
    if ($InstallBuildTools) {
        $installer = Join-Path $EvsLocal 'downloads\vs_BuildTools.exe'
        Assert-EvsMicrosoftSignature $installer
        $arguments = '--wait --passive --norestart --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended --add Microsoft.VisualStudio.Component.Windows11SDK.26100 --addProductLang en-US'
        $vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
        if (Test-Path -LiteralPath $vswhere) {
            $existing = & $vswhere -latest -version '[17.0,18.0)' -products Microsoft.VisualStudio.Product.BuildTools -property installationPath
            if ($LASTEXITCODE -ne 0) { throw '導入済みBuild Toolsの確認に失敗しました。' }
            if ($existing) { $arguments = 'modify --installPath "' + $existing + '" ' + $arguments }
        }
        $process = Start-Process -FilePath $installer -ArgumentList $arguments -Wait -PassThru
        if ((Get-EvsInstallerOutcome $process.ExitCode) -eq 'restart-required') { Save-EvsRestartRequirement; $exitCode = 3010 }
    }
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    $exitCode = 1
} finally {
    if ($transcribing) { Stop-Transcript | Out-Null }
}
exit $exitCode
