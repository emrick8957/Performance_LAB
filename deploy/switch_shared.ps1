[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string] $InstallRoot,
    [Parameter(Mandatory)] [string] $Candidate,
    [Parameter(Mandatory)] [ValidatePattern('^[a-f0-9]{40}$')] [string] $Commit,
    [string] $Site = 'http://:8080',
    [int] $EditorPort = 8766,
    [int] $AdminPort = 8767,
    [string] $PublicUrl
)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$OutputEncoding = [Console]::OutputEncoding
$root = (Resolve-Path -LiteralPath $InstallRoot).Path
$source = (Resolve-Path -LiteralPath $Candidate).Path
$app = Join-Path $root 'app'
$private = Join-Path $root 'private'
$db = (Resolve-Path -LiteralPath (Join-Path $private 'workspace.sqlite')).Path
$python = (Resolve-Path -LiteralPath (Join-Path $root 'runtime\python\python.exe')).Path
$caddy = (Resolve-Path -LiteralPath (Join-Path $root 'runtime\caddy.exe')).Path
$serve = Join-Path $app 'serve_shared.py'
$caddyConfig = Join-Path $app 'deploy\Caddyfile'
$hashPath = Join-Path $private 'caddy-bcrypt.txt'
$recordPath = Join-Path $private '运行状态.json'
$run = if (Test-Path -LiteralPath $recordPath) {
    Get-Content -LiteralPath $recordPath -Encoding UTF8 -Raw | ConvertFrom-Json
}
$localSite = $Site
# Keep Caddy's configured port while probing from the same machine.
if ($Site -match '^([a-z]+://):([0-9]+)/?$') {
    $localSite = $Matches[1] + '127.0.0.1:' + $Matches[2]
}
$gatewayPort = ([uri]$localSite).Port
$loopback = "http://127.0.0.1:$gatewayPort"
$admin = "http://127.0.0.1:$AdminPort"
if (-not $PublicUrl) { $PublicUrl = $loopback }
$PublicUrl = $PublicUrl.TrimEnd('/')
if (@($EditorPort,$AdminPort,$gatewayPort | Select-Object -Unique).Count -ne 3) {
    throw 'The gateway, editor, and admin ports must be distinct.'
}
if ($run -and $run.Site -and $run.Site -ne $Site) { throw 'The configured Caddy site differs from the active release.' }
if ($run -and $run.Administrator -and ([uri]$run.Administrator).Port -ne $AdminPort) {
    throw 'The configured admin port differs from the active release.'
}

$files = @('serve_shared.py','shared_store.py','requirements-shared.txt','dist\index.html','dist\admin.html',
           'deploy\start_shared.ps1','deploy\Caddyfile')
foreach ($file in $files) {
    foreach ($folder in @($source,$app)) {
        $resolved = (Resolve-Path -LiteralPath (Join-Path $folder $file)).Path
        if (-not $resolved.StartsWith($folder.TrimEnd([char]92)+[char]92,[StringComparison]::OrdinalIgnoreCase)) {
            throw "Deployment file escaped its directory: $file"
        }
    }
}
$oldRequirements = (Get-Content -LiteralPath (Join-Path $app 'requirements-shared.txt') -Raw).Trim()
$newRequirements = (Get-Content -LiteralPath (Join-Path $source 'requirements-shared.txt') -Raw).Trim()
if (($oldRequirements -replace "\s+",' ') -ne ($newRequirements -replace "\s+",' ')) {
    throw 'Runtime requirements changed. Prepare the portable Python runtime before switching.'
}
$hash = (Get-Content -LiteralPath $hashPath -Raw).Trim()
$login = Get-Content -LiteralPath (Join-Path $private '公网入口口令.txt') -Encoding UTF8
$password = $login[1].Split('：',2)[1]
$auth = @{Authorization='Basic '+[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes("lab:$password"))}
$env:LAB_SITE = $Site
$env:LAB_GATEWAY_HASH = $hash
$env:LAB_EDITOR_PORT = [string]$EditorPort
try {
    & $caddy validate --config (Join-Path $source 'deploy\Caddyfile') --adapter caddyfile
    if ($LASTEXITCODE) { throw 'Candidate gateway configuration is invalid.' }
} finally {
    Remove-Item Env:\LAB_GATEWAY_HASH -ErrorAction SilentlyContinue
}

function Find-ManagedProcess([int] $ProcessId, [string] $Executable, [string] $Argument) {
    if (-not $ProcessId) { return }
    $details = Get-CimInstance Win32_Process -Filter "ProcessId=$ProcessId"
    if ($details -and $details.ExecutablePath -ieq $Executable -and $details.CommandLine -and $details.CommandLine.Contains($Argument)) {
        if ($Executable -ieq $python -and (-not $details.CommandLine.Contains($db) -or $details.CommandLine -notmatch '\sserve(\s|$)')) {
            return
        }
        Get-Process -Id $ProcessId -ErrorAction SilentlyContinue
    }
}
$oldApi = Find-ManagedProcess $run.ApiPid $python $serve
$oldGateway = Find-ManagedProcess $run.GatewayPid $caddy $caddyConfig
$expected = @{ $EditorPort=$oldApi.Id; $AdminPort=$oldApi.Id; $gatewayPort=$oldGateway.Id }
$listening = [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners()
foreach ($port in $expected.Keys) {
    if ($port -in $listening.Port) {
        $owners = @(Get-NetTCPConnection -LocalPort $port -State Listen | Select-Object -ExpandProperty OwningProcess -Unique)
        if ($owners.Count -ne 1 -or $owners[0] -ne $expected[$port]) {
            throw "An unrecognized process owns TCP $port."
        }
    }
}

$jobRoot = Join-Path $private ('deployments\'+$Commit.Substring(0,7)+'-'+(Get-Date -Format 'yyyyMMdd-HHmmss')+'-'+[guid]::NewGuid().ToString('N').Substring(0,6))
$previous = Join-Path $jobRoot 'previous-app'
[IO.Directory]::CreateDirectory($previous) | Out-Null
if ($run) { Copy-Item -LiteralPath $recordPath -Destination (Join-Path $jobRoot 'previous-run.json') }
foreach ($file in $files) {
    $path = Join-Path $previous $file
    [IO.Directory]::CreateDirectory((Split-Path -Parent $path)) | Out-Null
    Copy-Item -LiteralPath (Join-Path $app $file) -Destination $path
}
$backup = Join-Path $jobRoot 'workspace.sqlite'
& $python -X utf8 $serve --db $db backup $backup
if ($LASTEXITCODE) { throw 'Workspace backup failed.' }
$before = (& $python -X utf8 $serve --db $backup status) | ConvertFrom-Json
if ($LASTEXITCODE -or $before.integrity -ne 'ok' -or $before.orphans -ne 0) { throw 'Workspace backup integrity failed.' }
"备份已核验 $backup"
$originalWorkspace = if ($oldApi) {
    Invoke-RestMethod -Uri "$admin/api/workspace" -NoProxy -TimeoutSec 8
}

function Stop-Managed($process) {
    if ($process -and -not $process.HasExited) {
        Stop-Process -InputObject $process -Force
        if (-not $process.WaitForExit(7000)) { throw "Process $($process.Id) did not stop." }
    }
}

function Start-Release {
    $launcher = Join-Path $app 'deploy\start_shared.ps1'
    $output = & $launcher -PythonExe $python -CaddyExe $caddy -Database $db -GatewayHashFile $hashPath -Site $Site -EditorPort $EditorPort -AdminPort $AdminPort
    $live = $output | Where-Object {$_.PSObject.Properties['ApiPid'] -and $_.PSObject.Properties['GatewayPid']} | Select-Object -Last 1
    if (-not $live) { throw 'The shared launcher did not return process IDs.' }
    $live
}

function Test-Release([string] $Address) {
    $expectedPage = ([regex]'<body>').Replace([IO.File]::ReadAllText((Join-Path $app 'dist\index.html')), '<body data-shared-lab="public">', 1)
    $guest = Invoke-WebRequest -Uri "$Address/" -SkipHttpErrorCheck -NoProxy -MaximumRedirection 0 -TimeoutSec 8
    if ($guest.StatusCode -ne 401 -or ($guest.Headers['X-Performance-LAB'] -join '') -ne 'shared-single-operator') {
        throw "The endpoint does not identify the Performance LAB gateway."
    }
    $editor = Invoke-WebRequest -Uri "$Address/" -Headers $auth -SkipHttpErrorCheck -NoProxy -MaximumRedirection 0 -TimeoutSec 8
    $denied = Invoke-WebRequest -Uri "$Address/admin.html" -Headers $auth -SkipHttpErrorCheck -NoProxy -MaximumRedirection 0 -TimeoutSec 8
    $local = Invoke-WebRequest -Uri "$admin/admin.html" -SkipHttpErrorCheck -NoProxy -TimeoutSec 8
    if ($editor.StatusCode -ne 200 -or $editor.Content -cne $expectedPage -or $denied.StatusCode -ne 404 -or $local.StatusCode -ne 200) {
        throw 'Workbench build or admin routing verification failed.'
    }
    $after = (& $python -X utf8 $serve --db $db status) | ConvertFrom-Json
    if ($LASTEXITCODE -or $after.integrity -ne 'ok' -or $after.orphans -ne 0 -or $after.revision -lt $before.revision) {
        throw 'The live workspace failed integrity or revision verification.'
    }
    if ($after.revision -eq $before.revision) {
        foreach ($property in @('suites','results','imports','trash','audit','published')) {
            if ($before.$property -ne $after.$property) { throw "Workspace verification failed for $property." }
        }
    }
    if ($originalWorkspace -and $after.revision -eq $originalWorkspace.revision) {
        $liveWorkspace = Invoke-RestMethod -Uri "$admin/api/workspace" -NoProxy -TimeoutSec 8
        if ($liveWorkspace.revision -eq $originalWorkspace.revision -and
            ($liveWorkspace | ConvertTo-Json -Depth 95 -Compress) -cne ($originalWorkspace | ConvertTo-Json -Depth 95 -Compress)) {
            throw 'The application changed the existing workspace during the switch.'
        }
    }
    "验证成功 $Address · 工作区修订 $($after.revision)"
}

function Save-Release($live, [string] $revision) {
    $live | Add-Member NoteProperty Commit $revision -Force
    $live | Add-Member NoteProperty Backup $backup -Force
    $live | Add-Member NoteProperty DeployedAt (Get-Date).ToString('o') -Force
    $live | Add-Member NoteProperty PreviousApp $previous -Force
    $nextRecord = Join-Path $jobRoot 'active-run.json'
    [IO.File]::WriteAllText($nextRecord,($live | ConvertTo-Json),[Text.UTF8Encoding]::new($false))
    $tempRecord = Join-Path $private ('running-'+[guid]::NewGuid().ToString('N')+'.tmp')
    Copy-Item -LiteralPath $nextRecord -Destination $tempRecord
    for ($attempt=0; $attempt -lt 20; $attempt++) {
        try { [IO.File]::Move($tempRecord,$recordPath,$true); break }
        catch [IO.IOException], [UnauthorizedAccessException] {
            if ($attempt -eq 19) { throw }
            Start-Sleep -Milliseconds 75
        }
    }
}

$cutover = $false
$newRun = $null
try {
    $cutover = $true
    Stop-Managed $oldGateway
    Stop-Managed $oldApi
    "切换应用 $Commit"
    foreach ($file in $files) {
        Copy-Item -LiteralPath (Join-Path $source $file) -Destination (Join-Path $app $file) -Force
    }
    $newRun = Start-Release
    Test-Release $PublicUrl
    Save-Release $newRun $Commit
    "已部署 $Commit"
    "部署记录 $jobRoot"
} catch {
    $cause = $_
    if ($cutover) {
        "切换失败，恢复上一版应用。原因：$($cause.Exception.Message)"
        Stop-Managed (Find-ManagedProcess $newRun.GatewayPid $caddy $caddyConfig)
        Stop-Managed (Find-ManagedProcess $newRun.ApiPid $python $serve)
        Stop-Managed $oldGateway
        Stop-Managed $oldApi
        foreach ($file in $files) {
            Copy-Item -LiteralPath (Join-Path $previous $file) -Destination (Join-Path $app $file) -Force
        }
        $restored = Start-Release
        Test-Release $loopback
        Save-Release $restored $run.Commit
        "应用回退成功，SQLite 保持原工作区"
    }
    throw $cause
}