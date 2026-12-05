[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string] $LlamaServer,
    [Parameter(Mandatory)] [string] $Model,
    [string] $ExpectedModelSha256 = '270cba1bd5109f42d03350f60406024560464db173c0e387d91f0426d3bd256d',
    [int] $Port = 59321,
    [string] $OutputDirectory = (Join-Path $env:TEMP ('local-ai-llama-backend-' + [guid]::NewGuid().ToString('N')))
)

$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Path $OutputDirectory -Force | Out-Null
$receiptPath = Join-Path $OutputDirectory 'receipt.json'
$server = (Resolve-Path -LiteralPath $LlamaServer).Path
$modelPath = (Resolve-Path -LiteralPath $Model).Path
$modelHash = (Get-FileHash -LiteralPath $modelPath -Algorithm SHA256).Hash.ToLowerInvariant()
if ($modelHash -ne $ExpectedModelSha256.ToLowerInvariant()) {
    throw "GGUF SHA-256 mismatch. Expected $ExpectedModelSha256; got $modelHash."
}
if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
    throw "Port $Port is already listening; choose an unused port."
}

$stdout = Join-Path $OutputDirectory 'llama-server.stdout.log'
$stderr = Join-Path $OutputDirectory 'llama-server.stderr.log'
$receipt = [ordered]@{
    status = 'RUNNING'; backend = [ordered]@{ path = $server; sha256 = (Get-FileHash -LiteralPath $server -Algorithm SHA256).Hash.ToLowerInvariant() }
    model = [ordered]@{ path = $modelPath; sha256 = $modelHash }
    port = $Port; completion = $null
}
$receipt | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $receiptPath -Encoding UTF8
$process = $null
try {
    # --host confines the temporary test service to this machine. The process object
    # is retained so cleanup never targets another user's service.
    $process = Start-Process -FilePath $server -ArgumentList @('-m', $modelPath, '--host', '127.0.0.1', '--port', $Port, '-ngl', '0') `
        -RedirectStandardOutput $stdout -RedirectStandardError $stderr -PassThru
    $uri = "http://127.0.0.1:$Port/completion"
    $deadline = [DateTime]::UtcNow.AddSeconds(45)
    do {
        Start-Sleep -Milliseconds 250
        if ($process.HasExited) { throw "llama-server exited with code $($process.ExitCode). See $stderr" }
        try { $ready = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/health" -UseBasicParsing -TimeoutSec 2; break }
        catch { $ready = $null }
    } while ([DateTime]::UtcNow -lt $deadline)
    if ($null -eq $ready) { throw "llama-server did not become ready within 45 seconds. See $stderr" }

    $response = Invoke-RestMethod -Uri $uri -Method Post -ContentType 'application/json' `
        -Body (@{ prompt = 'Once upon a time'; n_predict = 8; temperature = 0 } | ConvertTo-Json -Compress) -TimeoutSec 30
    $text = [string]$response.content
    if ([string]::IsNullOrWhiteSpace($text)) { throw 'Completion response contained no text.' }
    $receipt.completion = [ordered]@{ nonEmpty = $true; length = $text.Length; text = $text }
    $receipt.status = 'PASS'
}
catch {
    $receipt.status = 'FAIL'
    $receipt.error = $_.Exception.Message
    throw
}
finally {
    if ($null -ne $process -and -not $process.HasExited) { Stop-Process -Id $process.Id -Force }
    $receipt | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $receiptPath -Encoding UTF8
}
