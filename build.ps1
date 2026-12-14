#requires -Version 7.4
. "$PSScriptRoot/backend-java/tools/common.ps1"
Assert-CourseJava
Push-Location $CourseModule
try {
    & ./mvnw.cmd -B -ntp '-DskipTests' clean package
    if ($LASTEXITCODE) { throw 'Java package failed.' }
} finally { Pop-Location }
Push-Location "$PSScriptRoot/frontend"
$oldBase = $env:VITE_COURSE_API_BASE_URL
try {
    $env:VITE_COURSE_API_BASE_URL = '/api/v1'
    if (!(Test-Path node_modules/.bin/vite.cmd)) {
        & npm.cmd ci
        if ($LASTEXITCODE) { throw 'npm ci failed.' }
    }
    & npm.cmd run build:course -- --outDir build/course
    if ($LASTEXITCODE) { throw 'Course frontend build failed.' }
} finally {
    $env:VITE_COURSE_API_BASE_URL = $oldBase
    Pop-Location
}
