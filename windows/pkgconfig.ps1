# Private build helper. The complete, unmodified MSYS2 package is bundled as ZIP.
function Use-EvsPkgConfig {
    $archive=Join-Path $PSScriptRoot 'vendor\pkgconf-2.3.0-windows-x64.zip'
    $expected='b42155bd16a22de3bd63244e4032951decbf27111225b47b4e5b2e77b2b3d668'
    if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant() -ne $expected) { throw '同梱pkg-configの検証に失敗しました。' }
    $destination=Join-Path $EvsLocal 'tools\pkgconf-2.3.0'
    # Small archive; re-extract to repair an interrupted setup as well.
    Expand-Archive -LiteralPath $archive -DestinationPath $destination -Force
    $exe=Join-Path $destination 'mingw64\bin\pkg-config.exe'
    $dll=Join-Path $destination 'mingw64\bin\libpkgconf-5.dll'
    if (-not (Test-Path -LiteralPath $exe) -or -not (Test-Path -LiteralPath $dll)) { throw '専用pkg-configの展開が完了していません。' }
    Invoke-Checked $exe @('--version')
    $env:PKG_CONFIG=$exe
    # vcpkg's supported passthrough keeps this host-only tool choice out of package ABIs.
    $env:VCPKG_KEEP_ENV_VARS='PKG_CONFIG'
    Write-Host '専用pkg-configの準備ができました（2.3.0）。'
}
