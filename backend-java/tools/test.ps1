. (Join-Path $PSScriptRoot 'common.ps1')
Assert-CourseJava
$configuration = Join-Path $script:CourseLocal 'test.properties'
if (-not (Test-Path -LiteralPath $configuration -PathType Leaf)) {
    throw 'Missing .local/test.properties. Run tools/configure-local.ps1 first.'
}
Push-Location -LiteralPath $script:CourseModule
try {
    & (Join-Path $script:CourseModule 'mvnw.cmd') -B -ntp "-Dspring.config.additional-location=file:$configuration" test
    if ($LASTEXITCODE -ne 0) { throw 'Java tests failed.' }
} finally { Pop-Location }
