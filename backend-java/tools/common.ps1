$ErrorActionPreference = 'Stop'
$script:CourseModule = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$script:CourseWorkspace = [IO.Path]::GetFullPath((Join-Path $script:CourseModule '..'))
$script:CourseLocal = Join-Path $script:CourseModule '.local'
$script:CourseContainer = 'voicetransl-course-mysql'
$script:CourseVolume = 'voicetransl-course-mysql-data'
$script:CourseImage = 'mysql:8.0.43'

function Resolve-CoursePython([string] $Python) {
    if ($Python) {
        return (Get-Command $Python -CommandType Application).Source
    }

    $uv = Get-Command uv -CommandType Application -ErrorAction SilentlyContinue
    if (!$uv) { throw 'Install uv and add it to PATH, or set COURSE_PYTHON to a configured Python 3.12+ interpreter.' }

    $PSNativeCommandUseErrorActionPreference = $false
    $backend = Join-Path $script:CourseWorkspace 'backend'
    Push-Location -LiteralPath $backend
    try {
        & $uv.Source sync --locked --inexact --no-dev | Out-Host
        if ($LASTEXITCODE -ne 0) { throw "uv sync failed in $backend (exit $LASTEXITCODE)." }

        # ASCII JSON preserves non-ASCII project paths across Windows pipe encodings.
        $encoded = & $uv.Source run --no-sync python -I -c 'import json, sys; print(json.dumps(sys.executable))'
        if ($LASTEXITCODE -ne 0) { throw "uv could not resolve the Python executable in $backend (exit $LASTEXITCODE)." }
        $executable = ConvertFrom-Json -InputObject $encoded
        if (!$executable -or ![IO.Path]::IsPathFullyQualified($executable) -or
                !(Test-Path -LiteralPath $executable -PathType Leaf)) {
            throw "uv returned an invalid Python executable in $backend."
        }
        return $executable
    } finally { Pop-Location }
}

function Invoke-CourseWslc([string[]] $Arguments, [switch] $AllowFailure) {
    $captured = @(& wslc @Arguments 2>&1)
    $status = $LASTEXITCODE
    if ($status -ne 0 -and -not $AllowFailure) {
        throw "wslc $($Arguments[0]) failed (exit $status). No credentials or raw output were printed."
    }
    return [pscustomobject]@{ ExitCode = $status; Text = ($captured -join "`n") }
}

function Assert-CourseEngine {
    $null = Get-Command wslc -ErrorAction Stop
    $null = Invoke-CourseWslc -Arguments @('version')
    $null = Invoke-CourseWslc -Arguments @('info')
}

function Get-CourseContainer {
    $result = Invoke-CourseWslc -Arguments @('inspect', $script:CourseContainer) -AllowFailure
    if ($result.ExitCode -ne 0) {
        # A missing named resource differs from a failed engine; verify the engine first.
        Assert-CourseEngine
        return $null
    }
    try { return @($result.Text | ConvertFrom-Json)[0] }
    catch { throw 'Cannot read course container identity.' }
}

function Get-CourseVolume {
    $result = Invoke-CourseWslc -Arguments @('volume', 'inspect', $script:CourseVolume) -AllowFailure
    if ($result.ExitCode -ne 0) { Assert-CourseEngine; return $null }
    try { return @($result.Text | ConvertFrom-Json)[0] }
    catch { throw 'Cannot read course volume identity.' }
}

function Assert-CourseLabels($labels) {
    if ($null -eq $labels -or $labels.'com.voicetransl.project' -cne 'java-web-course') {
        throw 'Course resource ownership label does not match; refusing to modify it.'
    }
    try { $workspace = [IO.Path]::GetFullPath($labels.'com.voicetransl.workspace').TrimEnd('\', '/') }
    catch { throw 'Course workspace label is invalid.' }
    if ($workspace -ine $script:CourseWorkspace.TrimEnd('\', '/')) {
        throw 'Course resource belongs to another workspace; refusing to modify it.'
    }
}

function Assert-CourseContainer($container) {
    if (-not $container -or $container.Name.TrimStart('/') -cne $script:CourseContainer -or
            $container.Config.Image -cne $script:CourseImage) {
        throw 'Course container name/image does not match.'
    }
    Assert-CourseLabels $container.Config.Labels
    $dataMounts = @($container.Mounts | Where-Object { $_.Destination -eq '/var/lib/mysql' })
    if ($dataMounts.Count -ne 1 -or $dataMounts[0].Type -cne 'volume' -or
            $dataMounts[0].Name -cne $script:CourseVolume) {
        throw 'Course container data-volume identity does not match.'
    }
    # WSLC 3.0.5 exposes published bindings at top-level Ports.
    $ports = @($container.Ports.'3306/tcp')
    if ($ports.Count -ne 1 -or $ports[0].HostIp -cne '127.0.0.1' -or
            "$($ports[0].HostPort)" -cne '3307') {
        throw 'Course container must publish only MySQL at 127.0.0.1:3307.'
    }
    $volume = Get-CourseVolume
    if (-not $volume -or $volume.Name -cne $script:CourseVolume) { throw 'Course volume is missing.' }
    if ($volume.Labels -and $volume.Labels.'com.voicetransl.project') {
        Assert-CourseLabels $volume.Labels
    }
    # The original explicitly provisioned volume has no labels. Its identity is
    # established by this verified workspace container's exact named data mount.
}

function Assert-CourseJava {
    $details = @(& java -version 2>&1) -join "`n"
    if ($LASTEXITCODE -ne 0 -or $details -notmatch 'version "21(?:\.|\")') {
        throw 'Java 21 is required on the Windows PATH.'
    }
}

function Wait-CourseDatabaseReady([ValidateRange(1, 300)][int] $TimeoutSeconds = 60) {
    $deadline = [DateTime]::UtcNow.AddSeconds($TimeoutSeconds)
    do {
        # Use a bounded real connection; credentials expand only inside the
        # verified container, never on the host command line or in diagnostics.
        $result = Invoke-CourseWslc -Arguments @('exec', $script:CourseContainer, 'sh', '-c',
            'export MYSQL_PWD="$MYSQL_ROOT_PASSWORD"; exec mysql --protocol=TCP --host=127.0.0.1 --connect-timeout=2 --user=root --batch --skip-column-names --execute="SELECT 1"') -AllowFailure
        if ($result.ExitCode -eq 0 -and $result.Text.Trim() -eq '1') { return }
        if ([DateTime]::UtcNow -ge $deadline) { break }
        Start-Sleep -Milliseconds 500
    } while ([DateTime]::UtcNow -lt $deadline)
    throw "Course MySQL was not ready within $TimeoutSeconds seconds. Container and persistent data were retained; raw output suppressed."
}
