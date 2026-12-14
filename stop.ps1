#requires -Version 7.4
. "$PSScriptRoot/backend-java/tools/stack.ps1"
try { Stop-CourseStack } finally { $stackLock.Dispose() }
