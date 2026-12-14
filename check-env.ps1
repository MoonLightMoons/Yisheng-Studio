#requires -Version 7.4
param([string]$Python = $env:COURSE_PYTHON)
. "$PSScriptRoot/backend-java/tools/common.ps1"
Assert-CourseJava
Assert-CourseEngine
foreach ($command in 'javac.exe','node.exe','npm.cmd') { $null = Get-Command $command }
if ([int](& node.exe -p 'process.versions.node.split(".")[0]') -lt 20) { throw 'Use Node.js 20 or newer.' }
if (!$Python) {
    $Python = @("$PSScriptRoot/backend/.venv/Scripts/python.exe",
        "$HOME/miniforge3/envs/asmr/python.exe", 'python.exe') |
        Where-Object { Get-Command $_ -ErrorAction SilentlyContinue } | Select-Object -First 1
}
if (!$Python) { throw 'Set COURSE_PYTHON to a Python 3.12+ interpreter.' }
$Python = (Get-Command $Python -CommandType Application).Source
& $Python -s -c 'import sys; assert sys.version_info >= (3,12); import fastapi,uvicorn,yaml,pydantic,multipart,httpx,cryptography,websockets'
if ($LASTEXITCODE) { throw 'Install the backend dependencies in COURSE_PYTHON first.' }
Write-Host "Java 21, Node, npm, Python dependencies and WSLC ready. Python: $Python"
return $Python
