param()
. (Join-Path $PSScriptRoot 'common.ps1')
$configuration = Join-Path $script:CourseLocal 'application.properties'
if (-not (Test-Path -LiteralPath $configuration -PathType Leaf)) { throw 'Run configure-local.ps1 first.' }
$content = [IO.File]::ReadAllText($configuration)
$configured = [regex]::Match($content, '(?m)^app\.executor\.token[=:](.*)$')
$secretFile = Join-Path $script:CourseLocal 'executor-token.txt'
if (Test-Path -LiteralPath $secretFile -PathType Leaf) {
    $token = [IO.File]::ReadAllText($secretFile).Trim()
    if ($token -cnotmatch '^[!-~]{32,4096}$') { throw 'Existing executor token is invalid; no configuration changed.' }
    if ($configured.Success -and $configured.Groups[1].Value.Trim() -cne $token) { throw 'Java and executor token differ; existing secrets retained.' }
} elseif ($configured.Success) {
    $token = $configured.Groups[1].Value.Trim()
    if ($token -cnotmatch '^[!-~]{32,4096}$') { throw 'Existing Java executor token is invalid; nothing changed.' }
} else {
    $bytes = [byte[]]::new(48)
    $generator = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $generator.GetBytes($bytes) } finally { $generator.Dispose() }
    $token = [Convert]::ToBase64String($bytes)
}
if (-not (Test-Path -LiteralPath $secretFile)) {
    $stream = [IO.File]::Open($secretFile, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write)
    try { $bytes = [Text.UTF8Encoding]::new($false).GetBytes($token); $stream.Write($bytes,0,$bytes.Length) }
    finally { $stream.Dispose() }
}
$additions = [Collections.Generic.List[string]]::new()
if (-not $configured.Success) { $additions.Add("app.executor.token=$token") }
if ($content -notmatch '(?m)^app\.executor\.url[=:]') { $additions.Add('app.executor.url=http://127.0.0.1:8002') }
if ($content -notmatch '(?m)^app\.storage\.root[=:]') {
    $assets = (Join-Path $script:CourseLocal 'assets').Replace('\','/')
    $additions.Add("app.storage.root=$assets")
}
if ($additions.Count -gt 0) { [IO.File]::AppendAllText($configuration,"`n"+($additions -join "`n")+"`n",[Text.UTF8Encoding]::new($false)) }
Write-Host 'Executor configuration ready. Existing secrets retained; no service or database changed.'
