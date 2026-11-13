. (Join-Path $PSScriptRoot 'common.ps1')
$staging=$null
try {
    $output=Join-Path $EvsRoot 'diagnostics'
    New-Item -ItemType Directory -Force -Path $output | Out-Null
    $staging=Join-Path ([IO.Path]::GetTempPath()) ('evstools-logs-'+[Guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $staging | Out-Null
    $candidates=@()
    foreach ($folder in @('logs','vcpkg\buildtrees','vcpkg\installed\vcpkg')) {
        $path=Join-Path $EvsLocal $folder
        if (Test-Path -LiteralPath $path) {
            $candidates += @(Get-ChildItem -LiteralPath $path -File -Recurse | Where-Object { $_.Extension -in @('.log','.txt') -or $_.Name -eq 'issue_body.md' })
        }
    }
    $files=@($candidates | Sort-Object LastWriteTime -Descending | Select-Object -First 120)
    foreach ($file in $files) {
        $relative=$file.FullName.Substring($EvsLocal.Length).TrimStart([char[]]'\/')
        $target=Join-Path $staging $relative
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $target) | Out-Null
        if ($file.Length -le 2MB) { Copy-Item -LiteralPath $file.FullName -Destination $target }
        else { Get-Content -LiteralPath $file.FullName -Tail 1000 | Set-Content -LiteralPath $target -Encoding UTF8 }
    }
    [IO.File]::WriteAllText((Join-Path $staging 'README.txt'), "evsTools setup diagnostic logs. No recordings or camera config are collected.`r`nCreated: $((Get-Date).ToString('o'))`r`nRecent log files: $($files.Count)`r`n")
    $zip=Join-Path $output ('evsTools-logs-'+(Get-Date -Format 'yyyyMMdd-HHmmss')+'-'+[Guid]::NewGuid().ToString('N').Substring(0,6)+'.zip')
    Compress-Archive -Path (Join-Path $staging '*') -DestinationPath $zip
    Write-Host "ログをまとめました。このZIPを確認用に送れます。`n$zip"
} catch { Write-Host $_.Exception.Message -ForegroundColor Red; exit 1 }
finally { if ($staging -and (Test-Path -LiteralPath $staging)) { Remove-Item -LiteralPath $staging -Recurse -Force } }
