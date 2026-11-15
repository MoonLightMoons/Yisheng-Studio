param([Parameter(Mandatory)][ValidatePattern('^[a-z0-9_]{3,32}$')][string] $Username,
      [switch] $SkipBuild)
. (Join-Path $PSScriptRoot 'common.ps1')
Assert-CourseJava
$configuration = Join-Path $script:CourseLocal 'application.properties'
if (-not (Test-Path -LiteralPath $configuration -PathType Leaf)) { throw 'Local configuration is missing.' }
Push-Location -LiteralPath $script:CourseModule
try {
    if (-not $SkipBuild) {
        & (Join-Path $script:CourseModule 'mvnw.cmd') -B -ntp '-DskipTests' package
        if ($LASTEXITCODE -ne 0) { throw 'Build failed.' }
    }
    $password = Read-Host 'New administrator password (no existing user will be elevated)' -AsSecureString
    $buffer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($password)
    try {
        $env:VOICETRANSL_BOOTSTRAP_PASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($buffer)
        & java -jar (Join-Path $script:CourseModule 'target/voicetransl-java-backend-0.1.0-SNAPSHOT.jar') '--bootstrap-admin' "--config=$configuration" "--username=$Username"
        if ($LASTEXITCODE -ne 0) { throw 'Administrator bootstrap failed; existing accounts retained.' }
    } finally {
        Remove-Item Env:VOICETRANSL_BOOTSTRAP_PASSWORD -ErrorAction SilentlyContinue
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($buffer)
        $password.Dispose()
    }
} finally { Pop-Location }
