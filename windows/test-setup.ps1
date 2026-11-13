# Pure setup decisions and file recovery checks. Does not install or change Windows.
. (Join-Path $PSScriptRoot 'common.ps1')
. (Join-Path $PSScriptRoot 'setup-common.ps1')
$checks = 0
function Assert-Setup([bool]$Condition, [string]$Message) {
    if (-not $Condition) { throw $Message }
    $script:checks += 1
}
$folder = Join-Path ([IO.Path]::GetTempPath()) ('evstools-setup-tests-'+[Guid]::NewGuid().ToString('N'))
$EvsLocal = $folder
try {
    New-Item -ItemType Directory -Path $folder | Out-Null
    $plan = Get-EvsSetupPlan $false $false $false $false $false
    Assert-Setup ($plan.BuildSdk -and $plan.InstallBuildTools -and $plan.EnableLongPaths) 'Fresh PC plan is incomplete'
    $plan = Get-EvsSetupPlan $false $true $true $true $true
    Assert-Setup ($plan.BuildSdk -and -not $plan.InstallBuildTools -and -not $plan.EnableLongPaths) 'Existing tools should be reused'
    $plan = Get-EvsSetupPlan $false $true $true $false $true
    Assert-Setup $plan.InstallBuildTools 'Missing English pack must be installed'
    $plan = Get-EvsSetupPlan $false $true $false $true $true
    Assert-Setup $plan.InstallBuildTools 'Missing Windows SDK must be installed'
    $plan = Get-EvsSetupPlan $true $false $false $false $false
    Assert-Setup (-not $plan.BuildSdk -and -not $plan.InstallBuildTools -and -not $plan.EnableLongPaths) 'A complete SDK needs no compiler or registry changes'
    Assert-Setup ((Get-EvsInstallerOutcome 3010) -eq 'restart-required') 'Installer restart request was lost'
    Assert-Setup ((Get-EvsInstallerOutcome 1641) -eq 'restart-required') 'Installer reboot result was lost'
    Assert-Setup ((Get-EvsInstallerOutcome 0) -eq 'complete') 'Installer success is wrong'
    $failed = $false
    try { Get-EvsInstallerOutcome 1603 | Out-Null } catch { $failed = $true }
    Assert-Setup $failed 'Installer failure must stop the build'
    function Get-EvsVisualStudioBootstrapper { throw 'Unexpected installer download' }
    $restart = Invoke-EvsAdminPrerequisites $plan
    Assert-Setup (-not $restart) 'A completed environment must not download or elevate'
    $sdk = Join-Path $folder 'openeb-install'
    New-Item -ItemType Directory -Path $sdk | Out-Null
    $settings = [pscustomobject]@{ sdkRoot=$sdk }
    Assert-Setup (-not (Test-EvsPrivateSdkComplete $settings)) 'Partial SDK cannot be considered complete'
    [IO.File]::WriteAllText((Join-Path $sdk '.evstools-build-complete.json'),'{}')
    Assert-Setup (Test-EvsPrivateSdkComplete $settings) 'Completed private SDK should be reused'
    $previous = [pscustomobject]@{ restartBootTime='boot-1' }
    Assert-Setup (-not (Test-EvsRestartSatisfied $previous 'boot-1')) 'Rerunning before restart should remain paused'
    Assert-Setup (Test-EvsRestartSatisfied $previous 'boot-2') 'Rerunning after restart should continue'
    $modules = [ordered]@{}
    foreach ($name in @('numpy','cv2','h5py','flask','yaml','metavision_hal','metavision_core.event_io','metavision_sdk_base','metavision_sdk_core','metavision_sdk_stream','vmbpy')) {
        $modules[$name] = [pscustomobject]@{ ok=$true }
    }
    $report = [pscustomobject]@{ modules=[pscustomobject]$modules; ffmpeg=[pscustomobject]@{ok=$true}; evs_cameras=[pscustomobject]@{ids=@()}; frame_cameras=[pscustomobject]@{ids=@()} }
    $ready = Get-EvsSetupReadiness $report $true
    Assert-Setup ($ready.SoftwareReady -and -not $ready.CamerasConnected) 'Offline software readiness must be distinct from camera detection'
    $report.modules.metavision_hal.ok = $false
    $ready = Get-EvsSetupReadiness $report $false
    Assert-Setup (-not $ready.SoftwareReady -and 'metavision_hal' -in $ready.Pending) 'Native SDK failure must not show complete'
    $report.modules.metavision_hal.ok = $true
    $report.modules.vmbpy.ok = $false
    Assert-Setup (Get-EvsSetupReadiness $report $false).SoftwareReady 'EVS-only does not need Vimba'
    Assert-Setup (-not (Get-EvsSetupReadiness $report $true).SoftwareReady) 'BothView must require Vimba'
    $report.modules.vmbpy.ok = $true
    $report.evs_cameras.ids = @('EVS-A')
    Assert-Setup (Get-EvsSetupReadiness $report $false).CamerasConnected 'EVS-only camera detection failed'
    Assert-Setup (-not (Get-EvsSetupReadiness $report $true).CamerasConnected) 'BothView needs both cameras'
    $report.frame_cameras.ids = @('FRAME-A')
    Assert-Setup (Get-EvsSetupReadiness $report $true).CamerasConnected 'BothView camera detection failed'
    $report.ffmpeg.ok = $false
    Assert-Setup (-not (Get-EvsSetupReadiness $report $true).SoftwareReady) 'Missing video encoder must not show complete'
    $script:signature = [pscustomobject]@{ Status='Valid'; SignerCertificate=[pscustomobject]@{Subject='CN=Microsoft Corporation, O=Microsoft Corporation, C=US'} }
    function Get-AuthenticodeSignature { param([string]$LiteralPath) return $script:signature }
    Assert-EvsMicrosoftSignature 'unused.exe'
    $script:signature.SignerCertificate.Subject = 'CN=Someone Else, O=Microsoft Corporation'
    $failed = $false
    try { Assert-EvsMicrosoftSignature 'unused.exe' } catch { $failed = $true }
    Assert-Setup $failed 'A different signer must be rejected'
    $script:signature.Status = 'NotSigned'
    $failed = $false
    try { Assert-EvsMicrosoftSignature 'unused.exe' } catch { $failed = $true }
    Assert-Setup $failed 'An unsigned installer must be rejected'
    Write-Host "Setup recovery, restart, readiness and signer checks: $checks passed"
} finally {
    Remove-Item -LiteralPath $folder -Recurse -Force -ErrorAction SilentlyContinue
}
