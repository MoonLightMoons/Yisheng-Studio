. "$PSScriptRoot/common.ps1"
$stackFile = Join-Path $CourseLocal 'stack.json'
$null = New-Item -ItemType Directory -Force -Path $CourseLocal
$stackLock = [IO.File]::Open("$stackFile.lock", 'OpenOrCreate', 'ReadWrite', 'None')

function Save-CourseStack {
    $stack | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath "$stackFile.tmp"
    [IO.File]::Move("$stackFile.tmp", $stackFile, $true)
}

function Start-CourseProcess($Name, $Exe, $Folder, $Arguments, $Environment, $Health, $Headers = @{}) {
    $log = Join-Path $CourseLocal "$Name.log"
    $process = Start-Process -FilePath $Exe -WorkingDirectory $Folder -ArgumentList $Arguments `
        -Environment $Environment -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput $log -RedirectStandardError "$log.err"
    $stack.processes += @{ number=$process.Id; started=$process.StartTime.ToUniversalTime().Ticks; path=[IO.Path]::GetFullPath($Exe) }
    Save-CourseStack
    for ($attempt = 0; $attempt -lt 90; $attempt++) {
        if ($process.HasExited) { break }
        try {
            $response = Invoke-WebRequest $Health -Headers $Headers -TimeoutSec 2 -NoProxy
            if ($response.StatusCode -eq 200 -and !$process.HasExited) { return }
        } catch { Start-Sleep -Milliseconds 500 }
    }
    throw "Startup failed for $Name. Check $log and $log.err."
}

function Stop-CourseStack {
    if (!(Test-Path -LiteralPath $stackFile)) { return }
    $record = Get-Content -Raw -LiteralPath $stackFile | ConvertFrom-Json
    [array]::Reverse($record.processes)
    foreach ($entry in $record.processes) {
        $process = Get-Process -Id $entry.number -ErrorAction SilentlyContinue
        if (!$process) { continue }
        if ($process.StartTime.ToUniversalTime().Ticks -ne $entry.started -or $process.Path -ine $entry.path) {
            Write-Warning "Skipping reused PID $($entry.number)."
            continue
        }
        $process.Kill()
        if (!$process.WaitForExit(10000)) { throw 'Process did not stop.' }
    }
    if ($record.startedDatabase) { & "$CourseModule/tools/database.ps1" Stop }
    Remove-Item -LiteralPath $stackFile
}

function New-CourseDemoConfig {
    $dir = Join-Path $CourseLocal 'demo'
    $null = New-Item -Path $dir -ItemType Directory -Force
    foreach ($name in 'db','jwt','executor','admin') {
        $file = Join-Path $dir "$name.txt"
        if (!(Test-Path -LiteralPath $file)) {
            [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32)).ToLowerInvariant() |
                Set-Content -LiteralPath $file -NoNewline
        }
    }
    @"
spring.datasource.url=jdbc:mysql://127.0.0.1:3307/voicetransl_course_demo?connectionTimeZone=UTC&forceConnectionTimeZoneToSession=true&characterEncoding=UTF-8&useSSL=false&allowPublicKeyRetrieval=true
spring.datasource.username=vt_demo
spring.datasource.password=$(Get-Content "$dir/db.txt")
app.jwt.secret=$(Get-Content "$dir/jwt.txt")
app.jwt.issuer=course-demo
app.executor.token=$(Get-Content "$dir/executor.txt")
app.storage.root=$($dir.Replace('\','/'))/assets
"@ | Set-Content "$dir/demo.properties"
}
