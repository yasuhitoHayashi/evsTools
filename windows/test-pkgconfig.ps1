. (Join-Path $PSScriptRoot 'common.ps1')
. (Join-Path $PSScriptRoot 'pkgconfig.ps1')
$EvsLocal=Join-Path ([IO.Path]::GetTempPath()) ('evs-pkgconf-test-'+[Guid]::NewGuid().ToString('N'))
try {
    $script:checked=''
    function Invoke-Checked { param([string]$File,[string[]]$Arguments) if($Arguments[0] -ne '--version'){throw 'Unexpected invocation'}; $script:checked=$File }
    Use-EvsPkgConfig
    if ($env:PKG_CONFIG -ne $script:checked) { throw 'Private tool not selected' }
    if ($env:VCPKG_KEEP_ENV_VARS -ne 'PKG_CONFIG') { throw 'Build environment passthrough missing' }
    if (-not (Test-Path -LiteralPath (Join-Path $EvsLocal 'tools/pkgconf-2.3.0/mingw64/bin/libpkgconf-5.dll'))) { throw 'Companion DLL missing' }
    if (-not (Test-Path -LiteralPath (Join-Path $EvsLocal 'tools/pkgconf-2.3.0/COPYING'))) { throw 'Package licenses missing' }
    Write-Host 'Private pkg-config: archive verification, executable/DLL, license and environment checks passed'
} finally { Remove-Item -LiteralPath $EvsLocal -Recurse -Force -ErrorAction SilentlyContinue }
