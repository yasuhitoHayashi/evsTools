param([string]$TestPython='')
. (Join-Path $PSScriptRoot 'common.ps1')
if (-not $TestPython) { $TestPython=$EvsPython }
$testRoot=Join-Path ([IO.Path]::GetTempPath()) ('evstools-native-test-'+[Guid]::NewGuid().ToString('N'))
$EvsLocal=$testRoot
$env:PYTHONIOENCODING='utf-8'
try {
    New-Item -ItemType Directory -Path $testRoot | Out-Null
    $fixture=Join-Path $testRoot 'native fixture.py'
    [IO.File]::WriteAllText($fixture, "import sys`nprint('standard-output')`nprint('standard-error', file=sys.stderr)`nprint(sys.argv[2])`nsys.exit(int(sys.argv[1]))`n")
    Invoke-Checked $TestPython @($fixture,'0','argument with spaces') 'success.txt'
    $success=Get-Content -Raw -LiteralPath (Join-Path $testRoot 'logs\success.txt') -Encoding UTF8
    if ($success -notmatch 'standard-output' -or $success -notmatch 'standard-error' -or $success -notmatch 'argument with spaces') { throw 'Native output or arguments were lost' }
    $failed=$false
    try { Invoke-Checked $TestPython @($fixture,'7','failed-command') 'failure.txt' }
    catch { if ($_.Exception.Message -notmatch 'Failed \(7\)') { throw }; $failed=$true }
    if (-not $failed) { throw 'Nonzero native exit code was ignored' }
    $failure=Get-Content -Raw -LiteralPath (Join-Path $testRoot 'logs\failure.txt') -Encoding UTF8
    if ($failure -notmatch 'standard-error' -or $failure -notmatch 'Exit code: 7') { throw 'Failure details were not saved' }
    if ($ErrorActionPreference -ne 'Stop') { throw 'The caller error policy was not restored' }
    Write-Host 'Native stdout/stderr capture, arguments, exit code and error policy: 5 checks passed'
} finally { Remove-Item -LiteralPath $testRoot -Recurse -Force -ErrorAction SilentlyContinue }
