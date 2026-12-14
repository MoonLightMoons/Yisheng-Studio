#requires -Version 7.4
param([string]$Python = $env:COURSE_PYTHON)
. "$PSScriptRoot/backend-java/tools/common.ps1"
Assert-CourseJava
Assert-CourseEngine
foreach ($command in 'javac.exe','node.exe','npm.cmd') { $null = Get-Command $command }
if ([int](& node.exe -p 'process.versions.node.split(".")[0]') -lt 20) { throw 'Use Node.js 20 or newer.' }
$Python = Resolve-CoursePython $Python
& $Python -s -c 'import sys; assert sys.version_info >= (3,12); import fastapi,uvicorn,yaml,pydantic,multipart,httpx,cryptography,websockets' | Out-Host
if ($LASTEXITCODE) { throw "Python 3.12+ and the backend dependencies are required in $Python." }
Write-Host "Java 21, Node, npm, Python dependencies and WSLC ready. Python: $Python"
return $Python
