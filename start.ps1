#requires -Version 7.4
param(
    [switch]$Demo, [switch]$SkipBuild, [string]$Python = $env:COURSE_PYTHON,
    [ValidateRange(1024,65535)][int]$ApiPort = 8080,
    [ValidateRange(1024,65535)][int]$ExecutorPort = 8002,
    [ValidateRange(1024,65535)][int]$WebPort = 5181
)
. "$PSScriptRoot/backend-java/tools/stack.ps1"
try {
    if (Test-Path $stackFile) { throw 'Course services already registered. Run stop.ps1 before restarting.' }
    $ports = @($ApiPort,$ExecutorPort,$WebPort)
    if (($ports | Sort-Object -Unique).Count -ne 3) { throw 'Choose three distinct ports.' }
    foreach ($port in $ports) {
        if ($port -in 8001,5180,3307) { throw "Reserved port: $port" }
        $probe = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, $port)
        try { $probe.Start() } finally { $probe.Stop() }
    }
    $Python = & "$PSScriptRoot/check-env.ps1" -Python $Python
    if (!$SkipBuild) { & "$PSScriptRoot/build.ps1" }
    $jar = "$CourseModule/target/voicetransl-java-backend-0.1.0-SNAPSHOT.jar"
    $web = "$PSScriptRoot/frontend"
    foreach ($file in $jar,"$web/build/course/index.html","$web/node_modules/vite/bin/vite.js") {
        if (!(Test-Path -LiteralPath $file)) { throw 'Build first with build.ps1.' }
    }
    & "$CourseModule/tools/configure-local.ps1"
    $container = Get-CourseContainer
    if ($container) { Assert-CourseContainer $container }
    $stack = @{ startedDatabase=($container.State.Status -ne 'running'); processes=@() }
    Save-CourseStack
    try {
        & "$CourseModule/tools/database.ps1" Start -Create
        $config = "$CourseLocal/application.properties"
        $token = [IO.File]::ReadAllText("$CourseLocal/executor-token.txt").Trim()
        $data = "$CourseLocal/executor-data"
        if ($Demo) {
            New-CourseDemoConfig
            $config = "$CourseLocal/demo/demo.properties"
            $token = Get-Content "$CourseLocal/demo/executor.txt"
            $data = "$CourseLocal/demo/data"
        }
        & "$CourseModule/tools/database.ps1" Initialize -DemoOnly:$Demo
        if ($Demo -and !(Test-Path "$CourseLocal/demo/created")) {
            $old = $env:VOICETRANSL_BOOTSTRAP_PASSWORD
            try {
                $env:VOICETRANSL_BOOTSTRAP_PASSWORD = Get-Content "$CourseLocal/demo/admin.txt"
                & java -jar $jar --bootstrap-admin "--config=$config" --username=demo_admin
                if ($LASTEXITCODE) { throw 'Demo administrator setup failed.' }
                Set-Content "$CourseLocal/demo/created" 'demo_admin'
            } finally { $env:VOICETRANSL_BOOTSTRAP_PASSWORD = $old }
        }
        $executor = "http://127.0.0.1:$ExecutorPort"
        $api = "http://127.0.0.1:$ApiPort"
        $site = "http://127.0.0.1:$WebPort"
        Start-CourseProcess 'executor' $Python "$PSScriptRoot/backend" `
            "-s -m uvicorn app.main:app --host 127.0.0.1 --port $ExecutorPort --workers 1" `
            @{VOICETRANSL_INTERNAL_TOKEN=$token; VOICETRANSL_DATA_DIR=$data; PYTHONNOUSERSITE='1'} `
            "$executor/api/v1/health" @{Authorization="Bearer $token"}
        Start-CourseProcess 'course-api' (Get-Command java.exe).Source $CourseModule `
            "-jar `"$jar`" `"--spring.config.additional-location=file:$config`" --server.port=$ApiPort --server.address=127.0.0.1 --app.executor.url=$executor --app.cors.allowed-origins=$site" `
            @{} "$api/api/v1/health"
        Start-CourseProcess 'course-web' (Get-Command node.exe).Source $web `
            "node_modules/vite/bin/vite.js preview --config vite.course.config.ts --host 127.0.0.1 --port $WebPort --strictPort --outDir build/course" `
            @{VOICETRANSL_DEV_BACKEND_PORT="$ApiPort"} "$site/api/v1/health"
        Write-Host "Yisheng Studio: $site   Knife4j: $api/doc.html"
        if ($Demo) {
            Write-Host 'Demo only. Login: demo_admin. Local password file: backend-java/.local/demo/admin.txt'
            $oldUser = $env:COURSE_DEMO_USER
            $oldPassword = $env:COURSE_DEMO_PASSWORD
            try {
                $env:COURSE_DEMO_USER = 'demo_admin'
                $env:COURSE_DEMO_PASSWORD = Get-Content "$CourseLocal/demo/admin.txt"
                $zip = "$CourseLocal/demo/$([guid]::NewGuid()).zip"
                & $Python -X utf8 -s "$CourseModule/tools/demo.py" --url $api --output $zip --account-dir "$CourseLocal/demo"
                if ($LASTEXITCODE) { throw 'Offline demo failed.' }
            } finally {
                $env:COURSE_DEMO_USER = $oldUser
                $env:COURSE_DEMO_PASSWORD = $oldPassword
            }
        }
    } catch {
        Stop-CourseStack
        throw
    }
} finally { $stackLock.Dispose() }
