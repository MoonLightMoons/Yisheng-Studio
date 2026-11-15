param([ValidateRange(1, 65535)][int] $Port = 8080, [switch] $SkipBuild)
. (Join-Path $PSScriptRoot 'common.ps1')
Assert-CourseJava
$configuration = Join-Path $script:CourseLocal 'application.properties'
if (-not (Test-Path -LiteralPath $configuration -PathType Leaf)) {
    throw 'Missing .local/application.properties. Run tools/configure-local.ps1 first.'
}
$wrapper = Join-Path $script:CourseModule 'mvnw.cmd'
Push-Location -LiteralPath $script:CourseModule
try {
    if (-not $SkipBuild) {
        & $wrapper -B -ntp '-DskipTests' package
        if ($LASTEXITCODE -ne 0) { throw 'Java build failed; application was not started.' }
    }
    $artifact = Join-Path $script:CourseModule 'target/voicetransl-java-backend-0.1.0-SNAPSHOT.jar'
    if (-not (Test-Path -LiteralPath $artifact -PathType Leaf)) { throw 'Packaged Java application is missing.' }
    & java -jar $artifact "--spring.config.additional-location=file:$configuration" '--server.address=127.0.0.1' "--server.port=$Port"
    if ($LASTEXITCODE -ne 0) { throw "Java application exited with code $LASTEXITCODE." }
} finally { Pop-Location }
