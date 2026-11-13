# Verify the real bundled archive, extraction, reuse and interrupted-extraction repair.
# Does not execute Windows binaries or change machine settings.
. (Join-Path $PSScriptRoot 'common.ps1')
. (Join-Path $PSScriptRoot 'setup-common.ps1')
$testRoot = Join-Path ([IO.Path]::GetTempPath()) ('evstools-git-test-'+[Guid]::NewGuid().ToString('N'))
$EvsLocal = $testRoot
try {
    Use-EvsPrivateGit
    $exe = Join-Path $testRoot 'tools\mingit\cmd\git.exe'
    $original = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash
    Use-EvsPrivateGit
    if ((Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash -ne $original) { throw 'Git reuse changed the binary' }
    Remove-Item -LiteralPath $exe
    Use-EvsPrivateGit
    if ((Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash -ne $original) { throw 'Interrupted Git extraction was not repaired' }
    if ($env:GIT_CONFIG_GLOBAL -ne (Join-Path $testRoot 'gitconfig')) { throw 'Git config escaped the project' }
    Write-Host 'Bundled Git integrity, extraction, reuse and repair: 4 checks passed'
} finally { Remove-Item -LiteralPath $testRoot -Recurse -Force -ErrorAction SilentlyContinue }
