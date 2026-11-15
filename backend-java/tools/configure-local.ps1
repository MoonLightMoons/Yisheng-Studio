param()
. (Join-Path $PSScriptRoot 'common.ps1')
$null = New-Item -ItemType Directory -Path $script:CourseLocal -Force
$secretFile = Join-Path $script:CourseLocal 'bootstrap-secrets.json'
function New-CourseSecret([int] $Bytes = 32) {
    $buffer = New-Object byte[] $Bytes
    $generator = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $generator.GetBytes($buffer) } finally { $generator.Dispose() }
    return [Convert]::ToBase64String($buffer)
}
function Write-CourseNewFile([string] $Name, [string] $Content) {
    $path = Join-Path $script:CourseLocal $Name
    # Never overwrite an existing local configuration.
    if (Test-Path -LiteralPath $path) { return }
    try { $stream = [IO.File]::Open($path, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write) }
    catch { throw 'Local configuration could not be created, possibly due to a concurrent invocation. Retry after the other invocation finishes; existing files were retained.' }
    try {
        $bytes = [Text.UTF8Encoding]::new($false).GetBytes($Content)
        $stream.Write($bytes, 0, $bytes.Length)
    } finally { $stream.Dispose() }
}
if (-not (Test-Path -LiteralPath $secretFile -PathType Leaf)) {
    # Refuse to invent different credentials for pre-existing local bootstrap files.
    foreach ($name in @('mysql.env', 'dev-client.env', 'test-client.env', 'bootstrap-test.sql', 'application.properties', 'test.properties')) {
        if (Test-Path -LiteralPath (Join-Path $script:CourseLocal $name)) {
            throw 'Local configuration exists without bootstrap-secrets.json. Restore the matching secrets file; nothing was replaced.'
        }
    }
    $secrets = [ordered]@{
        mysql_root_password = New-CourseSecret
        mysql_app_password = New-CourseSecret
        mysql_test_password = New-CourseSecret
        jwt_secret = New-CourseSecret
    }
    Write-CourseNewFile 'bootstrap-secrets.json' ($secrets | ConvertTo-Json)
}
# Derive every file from the persisted winner, never uncommitted random values.
try { $secrets = Get-Content -LiteralPath $secretFile -Raw | ConvertFrom-Json }
catch { throw 'Bootstrap secrets could not be read. Retry after any concurrent invocation finishes; no credentials were replaced.' }
foreach ($name in @('mysql_root_password', 'mysql_app_password', 'mysql_test_password', 'jwt_secret')) {
    $value = $secrets.$name
    if ($value -isnot [string] -or $value -notmatch '^[A-Za-z0-9+/=]{32,}$') {
        throw 'Bootstrap secrets contain a missing or unsupported value; nothing was replaced.'
    }
}
Write-CourseNewFile 'mysql.env' @"
MYSQL_ROOT_PASSWORD=$($secrets.mysql_root_password)
MYSQL_DATABASE=voicetransl_course
MYSQL_USER=voicetransl_app
MYSQL_PASSWORD=$($secrets.mysql_app_password)
"@
Write-CourseNewFile 'dev-client.env' @"
MYSQL_PWD=$($secrets.mysql_app_password)
"@
Write-CourseNewFile 'test-client.env' @"
MYSQL_PWD=$($secrets.mysql_test_password)
"@
Write-CourseNewFile 'bootstrap-test.sql' @"
CREATE DATABASE IF NOT EXISTS voicetransl_course_test CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_as_cs;
CREATE USER IF NOT EXISTS 'voicetransl_test'@'%' IDENTIFIED BY '$($secrets.mysql_test_password)';
GRANT ALL PRIVILEGES ON voicetransl_course_test.* TO 'voicetransl_test'@'%';
"@
foreach ($profile in @(
    @{ File = 'application.properties'; Database = 'voicetransl_course'; User = 'voicetransl_app'; Password = $secrets.mysql_app_password },
    @{ File = 'test.properties'; Database = 'voicetransl_course_test'; User = 'voicetransl_test'; Password = $secrets.mysql_test_password }
)) {
    Write-CourseNewFile $profile.File @"
spring.datasource.url=jdbc:mysql://127.0.0.1:3307/$($profile.Database)?connectionTimeZone=UTC&forceConnectionTimeZoneToSession=true&characterEncoding=UTF-8&useSSL=false&allowPublicKeyRetrieval=true
spring.datasource.username=$($profile.User)
spring.datasource.password=$($profile.Password)
app.jwt.secret=$($secrets.jwt_secret)
app.jwt.issuer=voicetransl-course
app.jwt.ttl-seconds=3600
app.cors.allowed-origins=http://localhost:5181,http://127.0.0.1:5181
server.address=127.0.0.1
server.port=8080
"@
}
Write-Host 'Missing local configuration files created. Existing files and secrets retained. No database or service was changed.'
& (Join-Path $PSScriptRoot 'configure-executor.ps1')
