param([ValidateRange(1,65535)][int] $Port = 8002,
      [string] $Python = 'python.exe')
. (Join-Path $PSScriptRoot 'common.ps1')
if ($Port -in @(8001,5180)) { throw 'Protected existing-service port.' }
$secretFile = Join-Path $script:CourseLocal 'executor-token.txt'
if (-not (Test-Path -LiteralPath $secretFile -PathType Leaf)) { throw 'Create .local/executor-token.txt with a random service token and configure matching app.executor.token in Java.' }
$token = (Get-Content -LiteralPath $secretFile -Raw).Trim()
if ($token -cnotmatch '^[!-~]{32,4096}$') { throw 'Executor token must contain at least32 printable ASCII characters without spaces.' }
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) { throw 'Windows Python executable missing.' }
$previousToken = $env:VOICETRANSL_INTERNAL_TOKEN
$previousData = $env:VOICETRANSL_DATA_DIR
$previousNoSite = $env:PYTHONNOUSERSITE
try {
    $env:VOICETRANSL_INTERNAL_TOKEN = $token
    $env:VOICETRANSL_DATA_DIR = Join-Path $script:CourseLocal 'executor-data'
    $env:PYTHONNOUSERSITE = '1'
    Push-Location -LiteralPath (Join-Path $script:CourseWorkspace 'backend')
    try {
        & $Python -s -m uvicorn app.main:app --host 127.0.0.1 --port $Port --workers 1
        if ($LASTEXITCODE -ne 0) { throw 'Course executor exited with failure.' }
    } finally { Pop-Location }
} finally {
    $env:VOICETRANSL_INTERNAL_TOKEN = $previousToken
    $env:VOICETRANSL_DATA_DIR = $previousData
    $env:PYTHONNOUSERSITE = $previousNoSite
}
