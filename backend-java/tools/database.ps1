param([ValidateSet('Status', 'Start', 'Stop', 'Initialize')][string] $Action = 'Status',
      [switch] $Create, [switch] $TestOnly, [switch] $DemoOnly)
. (Join-Path $PSScriptRoot 'common.ps1')
Assert-CourseEngine
$container = Get-CourseContainer
if ($container) { Assert-CourseContainer $container }
if ($Action -eq 'Status') {
    if ($container) { Write-Host "${script:CourseContainer}: $($container.State.Status); MySQL 127.0.0.1:3307" }
    else { Write-Host 'Course MySQL container has not been created.' }
    return
}
if ($Action -eq 'Stop') {
    if ($container) { $null = Invoke-CourseWslc -Arguments @('stop', $script:CourseContainer) }
    Write-Host 'Course MySQL stopped if present. Persistent volume retained.'
    return
}
if (-not $container) {
    if (-not $Create -or $Action -ne 'Start') { throw 'Use -Action Start -Create to explicitly create a new course container.' }
    $environment = Join-Path $script:CourseLocal 'mysql.env'
    $testBootstrap = Join-Path $script:CourseLocal 'bootstrap-test.sql'
    foreach ($required in @($environment, $testBootstrap)) {
        if (-not (Test-Path -LiteralPath $required -PathType Leaf)) { throw 'Run tools/configure-local.ps1 before creating MySQL.' }
    }
    $image = Invoke-CourseWslc -Arguments @('image', 'inspect', $script:CourseImage) -AllowFailure
    if ($image.ExitCode -ne 0) { throw 'Required local mysql:8.0.43 image is missing. No image was pulled.' }
    $volume = Get-CourseVolume
    if ($volume) {
        if ($volume.Name -cne $script:CourseVolume) { throw 'Unexpected course volume name.' }
        Assert-CourseLabels $volume.Labels
    } else {
        $null = Invoke-CourseWslc -Arguments @('volume', 'create', '--label', 'com.voicetransl.project=java-web-course',
            '--label', "com.voicetransl.workspace=$script:CourseWorkspace", $script:CourseVolume)
    }
    $sqlDirectory = Join-Path $script:CourseWorkspace 'database'
    $null = Invoke-CourseWslc -Arguments @('run', '--detach', '--name', $script:CourseContainer,
        '--restart', 'no', '--label', 'com.voicetransl.project=java-web-course',
        '--label', "com.voicetransl.workspace=$script:CourseWorkspace", '--env-file', $environment,
        '--publish', '127.0.0.1:3307:3306', '--volume', "$($script:CourseVolume):/var/lib/mysql",
        '--volume', "$($sqlDirectory):/docker-entrypoint-initdb.d:ro",
        '--volume', "$($testBootstrap):/docker-entrypoint-initdb.d/002_test_database.sql:ro",
        $script:CourseImage, '--default-time-zone=+00:00')
    $container = Get-CourseContainer
    Assert-CourseContainer $container
} elseif ($container.State.Status -ne 'running') {
    $null = Invoke-CourseWslc -Arguments @('start', $script:CourseContainer)
    $container = Get-CourseContainer
    Assert-CourseContainer $container
}
if ($Action -eq 'Start') {
    Wait-CourseDatabaseReady
    Write-Host 'Course MySQL started at 127.0.0.1:3307. Existing databases were not reset.'
    return
}
if ($container.State.Status -ne 'running') { throw 'Course MySQL must be running before explicit schema initialization.' }
$schema = @('001_user.sql', '002_business.sql', '003_audit.sql') | ForEach-Object {
    Get-Content -LiteralPath (Join-Path $script:CourseWorkspace "database/$_") -Raw
}
$schema = $schema -join "`n"
$databases = @('voicetransl_course_test')
if ($DemoOnly) {
    $databases = @('voicetransl_course_demo')
    $password = [IO.File]::ReadAllText((Join-Path $script:CourseLocal 'demo/db.txt')).Trim()
    if ($password -cnotmatch '^[a-f0-9]{64}$') { throw 'Invalid local demo configuration.' }
    $bootstrap = @"
CREATE DATABASE IF NOT EXISTS voicetransl_course_demo CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_as_cs;
CREATE USER IF NOT EXISTS 'vt_demo'@'%' IDENTIFIED BY '$password';
GRANT ALL PRIVILEGES ON voicetransl_course_demo.* TO 'vt_demo'@'%';
"@
    $output = @($bootstrap | & wslc exec -i $script:CourseContainer sh -c 'export MYSQL_PWD="$MYSQL_ROOT_PASSWORD"; exec mysql --user=root' 2>&1)
    if ($LASTEXITCODE -ne 0) { throw 'Demo database initialization failed.' }
} elseif (-not $TestOnly) { $databases += 'voicetransl_course' }
foreach ($database in $databases) {
    # Credentials expand only inside the verified container; no password is in argv.
    $sql = "USE $database;`n$schema"
    $output = @($sql | & wslc exec -i $script:CourseContainer sh -c 'export MYSQL_PWD="$MYSQL_ROOT_PASSWORD"; exec mysql --user=root --default-character-set=utf8mb4' 2>&1)
    if ($LASTEXITCODE -ne 0) { throw "Schema initialization failed for $database; raw SQL output suppressed." }
}
Write-Host 'Course schemas initialized with CREATE TABLE IF NOT EXISTS. No database or user was reset.'
