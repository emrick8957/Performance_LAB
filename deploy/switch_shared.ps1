[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string] $InstallRoot,
    [Parameter(Mandatory)] [string] $Candidate,
    [Parameter(Mandatory)] [ValidatePattern('^[a-f0-9]{40}$')] [string] $Commit,
    [string] $Site = 'http://:8080',
    [int] $EditorPort = 8766,
    [int] $AdminPort = 8767,
    [int] $CatalogPort = 8768,
    [string] $PublicUrl,
    [string] $RollbackCandidate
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
$personal = Test-Path -LiteralPath "$db.team-private" -PathType Container
if ($personal) {
    foreach ($tree in @($app, $source)) {
        foreach ($part in @('team_gateway.py','team_state.py','team_ai.py','team_work.py','team_login.html')) {
            if (-not (Test-Path -LiteralPath (Join-Path $tree $part) -PathType Leaf)) { throw 'A converted database requires a team-aware release and rollback target.' }
        }
    }
}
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
if (-not $PublicUrl) { $PublicUrl = $loopback }
$PublicUrl = $PublicUrl.TrimEnd('/')
$launcherFile = 'deploy\start_shared.ps1'
$oldHasCatalog = (Get-Command -Name (Join-Path $app $launcherFile)).Parameters.ContainsKey('CatalogPort')
$newHasCatalog = (Get-Command -Name (Join-Path $source $launcherFile)).Parameters.ContainsKey('CatalogPort')
$ports = @($EditorPort, $AdminPort, $gatewayPort)
if ($oldHasCatalog -or $newHasCatalog) { $ports += $CatalogPort }
if (@($ports | Select-Object -Unique).Count -ne $ports.Count) {
    throw 'The gateway, editor, and local listener ports must be distinct.'
}
$oldSite = if ($run -and $run.Site) { $run.Site } else { $Site }
$oldAddress = if ($oldSite -match '^http://:(\d+)/?$') { 'http://127.0.0.1:'+$Matches[1] } else { $oldSite }
# An explicit HTTPS site may replace the old HTTP gateway. Rollback uses its original binding.
if ($oldSite -ne $Site -and ([uri]$localSite).Scheme -ne 'https') { throw 'A changed gateway binding requires an explicitly configured HTTPS site.' }
$oldAdminPort = if ($oldHasCatalog) { $CatalogPort } else { $AdminPort }
if ($run.Administrator -and ([uri]$run.Administrator).Port -ne $oldAdminPort) {
    throw 'The configured admin port differs from the active release.'
}
if ($run.LocalWorkbench -and ([uri]$run.LocalWorkbench).Port -ne $AdminPort) {
    throw 'The configured local workbench port differs from the active release.'
}

$files = @('serve_shared.py','shared_store.py','requirements-shared.txt','dist\index.html','dist\admin.html',
           $launcherFile,'deploy\Caddyfile')
$catalogFiles = @('config_catalog.py', 'src\config_catalog_seed.json')
$baselineFiles = @('baseline_governance.py', 'baseline_key.py', 'dual_path_projection.py')
$optionalFiles = $baselineFiles + @('ai_scope.py','scene_coach.py','scene_eval.py','ai_provider.py','ai_service.py','team_state.py','team_gateway.py','team_work.py','team_ai.py','team_login.html','build-support\nav-shell.json', 'super_admin.py')
$opsFiles = @('dist\analysis.html','dist\analysis-guest.html','dist\operations-admin.html') +
    @('__init__.py','access.py','backup.py','engine.py','governance.py','http.py','import_worker.py','kernel.js','presence.py','presence_worker.py','presentation.py','process.py','runtime.py','service.py','store.py','worker.cjs','migrate_workspace.py') |
    ForEach-Object {if ($_ -like 'dist\*') {$_} else {'operations\'+$_}}
$previousOps = Test-Path -LiteralPath (Join-Path $app 'dist\operations-admin.html')
# No OPS-capable candidate may enter the LAB-only release chain.
$isolated = ([uri]$PublicUrl).IsLoopback -and $Site -match '^https?://(127\.0\.0\.1|localhost|\[::1\])([:/]|$)'
if (-not $isolated -and (([uri]$PublicUrl).Scheme -ne 'https' -or ([uri]$localSite).Scheme -ne 'https')) {
    throw 'Public LAB deployment requires HTTPS.'
}
if ((Test-Path -LiteralPath (Join-Path $source 'operations')) -or
    (Test-Path -LiteralPath (Join-Path $source 'src\ops'))) { throw 'Legacy runtime in candidate.' }
foreach ($dir in @($source, $app)) {
    $allowed = @('index.html','admin.html')
    if ($dir -eq $app -and $previousOps) { $allowed += @('analysis.html','analysis-guest.html','operations-admin.html') }
    $artifacts = @(Get-ChildItem -LiteralPath (Join-Path $dir 'dist') -Force)
    if ($artifacts.Count -ne $allowed.Count -or @($artifacts | Where-Object {
        $_.Name -notin $allowed -or $_.PSIsContainer -or $_.LinkType
    }).Count) { throw "Unexpected site artifacts in $dir." }
}
if ($previousOps) {
    $opsProfile = Get-Content -Encoding UTF8 -Raw -LiteralPath (Join-Path $private 'ops-runtime.json') | ConvertFrom-Json
    if (-not (Test-Path -LiteralPath (Join-Path $opsProfile.root 'ops.sqlite') -PathType Leaf)) { throw 'Legacy database missing.' }
}
$previousFiles = $files
$candidateFiles = $files
if ($previousOps) { $previousFiles += $opsFiles }
if ($oldHasCatalog) { $previousFiles += $catalogFiles }
if ($newHasCatalog) { $candidateFiles += $catalogFiles }
foreach ($file in $optionalFiles) {
    if (Test-Path -LiteralPath (Join-Path $app $file) -PathType Leaf) { $previousFiles += $file }
    if (Test-Path -LiteralPath (Join-Path $source $file) -PathType Leaf) { $candidateFiles += $file }
}

function Copy-ReleaseFiles($folder, $destination, $paths) {
    foreach ($file in $paths) {
        $resolved = (Resolve-Path -LiteralPath (Join-Path $folder $file)).Path
        if (-not $resolved.StartsWith($folder.TrimEnd([char]92)+[char]92,[StringComparison]::OrdinalIgnoreCase)) {
            throw "Deployment file escaped its directory: $file"
        }
        $target = Join-Path $destination $file
        [IO.Directory]::CreateDirectory((Split-Path -Parent $target)) | Out-Null
        # Newly staged files can still be opened exclusively during the next copy.
        # Retry sharing and lock violations only, including during rollback.
        for ($attempt = 0; ; $attempt++) {
            try {
                Copy-Item -LiteralPath $resolved -Destination $target -Force -ErrorAction Stop
                break
            } catch [System.IO.IOException] {
                $code = $_.Exception.HResult -band 0xffff
                if ($code -notin 32,33 -or $attempt -ge 20) { throw }
                Start-Sleep -Milliseconds 150
            }
        }
    }
}

function Install-ReleaseFiles($folder, $paths) {
    Copy-ReleaseFiles $folder $app $paths
    foreach ($file in ($catalogFiles + $optionalFiles + $opsFiles)) {
        $target = Join-Path $app $file
        if ($file -notin $paths -and (Test-Path -LiteralPath $target -PathType Leaf)) {
            Remove-Item -LiteralPath $target -Force
        }
    }
}
$oldRequirements = (Get-Content -LiteralPath (Join-Path $app 'requirements-shared.txt') -Raw).Trim()
$newRequirements = (Get-Content -LiteralPath (Join-Path $source 'requirements-shared.txt') -Raw).Trim()
if (($oldRequirements -replace "\s+",' ') -ne ($newRequirements -replace "\s+",' ')) {
    throw 'Runtime requirements changed. Prepare the portable Python runtime before switching.'
}
$hash = (Get-Content -LiteralPath $hashPath -Raw).Trim()
$guestAuth = Join-Path $private 'guest-account.caddy'
if ((Test-Path -LiteralPath $guestAuth -PathType Leaf) -and
    -not (Select-String -LiteralPath (Join-Path $source 'deploy\Caddyfile') -Pattern 'LAB_GUEST_AUTH_IMPORT' -SimpleMatch -Quiet)) {
    throw 'The guest account is enabled and the candidate lacks guest access support.'
}
$login = Get-Content -LiteralPath (Join-Path $private '公网入口口令.txt') -Encoding UTF8
$password = $login[1].Split('：',2)[1]
$auth = @{Authorization='Basic '+[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes("lab:$password"))}
$env:LAB_SITE = $Site
$env:LAB_GATEWAY_HASH = $hash
$env:LAB_GUEST_AUTH_IMPORT = if (Test-Path -LiteralPath $guestAuth -PathType Leaf) { $guestAuth } else { 'guest-account-disabled-*.caddy' }
$env:LAB_EDITOR_PORT = [string]$EditorPort
$directHttp = Join-Path $private 'lab-http.caddy'
$directSite = $null
$env:LAB_HTTP_ACCESS_IMPORT = 'http-access-disabled-*.caddy'
if ($Site -match '^https://' -and (Test-Path -LiteralPath $directHttp -PathType Leaf)) {
    $directSite = 'http://' + ([uri]$Site).Host
    $entry = (Get-Content -LiteralPath $directHttp -Raw -Encoding UTF8).Trim() -replace '\s+', ' '
    if (80 -in @($gatewayPort, $EditorPort, $AdminPort, $CatalogPort)) {
        throw 'The additional HTTP entry requires a dedicated port 80.'
    }
    if ($entry -cne "$directSite { import lab_workbench }") {
        throw 'Invalid HTTP entry. Only a same-host import of lab_workbench is allowed.'
    }
    $env:LAB_HTTP_ACCESS_IMPORT = $directHttp
}
$legacyRedirect = Join-Path $private 'ops-http-redirect.caddy'
# Reuse an existing 8080 redirect listener only on explicitly enabled dual sites.
$env:LAB_HTTP_COMPAT_IMPORT = 'http-compat-disabled-*.caddy'
$env:LAB_HTTP_COMPAT_SITE = $null
if ($directSite -and (Test-Path -LiteralPath $legacyRedirect -PathType Leaf)) {
    $legacy = (Get-Content -LiteralPath $legacyRedirect -Raw -Encoding UTF8).Trim() -replace '\s+', ' '
    if ($legacy -ceq "http://:8080 { redir ${Site}{uri} 308 }") {
        $env:LAB_HTTP_COMPAT_IMPORT = 'lab_http_compat'
        $env:LAB_HTTP_COMPAT_SITE = "${directSite}:8080"
    }
}
$compatSite = $env:LAB_HTTP_COMPAT_SITE
$env:LAB_LEGACY_REDIRECT_IMPORT = if ($Site -match '^https://' -and (Test-Path -LiteralPath $legacyRedirect -PathType Leaf)) {$legacyRedirect} else {'redirect-not-configured-*.caddy'}
$tlsGlobal = Join-Path $private 'ops-tls-global.caddy'
$tlsSite = Join-Path $private 'ops-tls.caddy'
$env:LAB_TLS_GLOBAL_IMPORT = if (Test-Path -LiteralPath $tlsGlobal -PathType Leaf) {$tlsGlobal} else {'tls-global-not-configured-*.caddy'}
$env:LAB_TLS_CONFIG_IMPORT = if (Test-Path -LiteralPath $tlsSite -PathType Leaf) {$tlsSite} else {'tls-not-configured-*.caddy'}
try {
    & $caddy validate --config (Join-Path $source 'deploy\Caddyfile') --adapter caddyfile
    if ($LASTEXITCODE) { throw 'Candidate gateway configuration is invalid.' }
} finally {
    Remove-Item Env:\LAB_GATEWAY_HASH,Env:\LAB_TLS_GLOBAL_IMPORT,Env:\LAB_TLS_CONFIG_IMPORT,Env:\LAB_LEGACY_REDIRECT_IMPORT -ErrorAction SilentlyContinue
    Remove-Item Env:\LAB_GUEST_AUTH_IMPORT -ErrorAction SilentlyContinue
    Remove-Item Env:\LAB_HTTP_ACCESS_IMPORT -ErrorAction SilentlyContinue
    Remove-Item Env:\LAB_HTTP_COMPAT_IMPORT,Env:\LAB_HTTP_COMPAT_SITE -ErrorAction SilentlyContinue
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
if ($directSite) { $expected[80] = $oldGateway.Id }
if ($compatSite) { $expected[8080] = $oldGateway.Id }
if ($oldHasCatalog -or $newHasCatalog) {
    $expected[$CatalogPort] = if ($oldHasCatalog) { $oldApi.Id }
}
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
$rollbackRoot = $previous
$rollbackCommit = $run.Commit
$compatManifest = Join-Path $source 'deploy\rollback_compat.json'
if ($run.Commit -and (Test-Path -LiteralPath $compatManifest -PathType Leaf)) {
    $pin = Get-Content -LiteralPath $compatManifest -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($run.Commit -eq $pin.previous) {
        # A console already running before this upgrade cannot pass the new
        # argument. Accept only an independently tested, commit-bound package.
        if (-not $RollbackCandidate) {
            $stage = Join-Path $private "release-console\rollback\$Commit"
            $receipt = Join-Path $stage 'receipt.json'
            if (Test-Path -LiteralPath $receipt -PathType Leaf) {
                $proof = Get-Content -LiteralPath $receipt -Raw -Encoding UTF8 | ConvertFrom-Json
                if ($proof.target -cne $Commit -or $proof.compatible -cne $pin.compatible -or
                    $proof.previous -cne $run.Commit -or $proof.state -cne 'passed') {
                    throw 'Rollback acceptance does not match this release.'
                }
                $RollbackCandidate = Join-Path $stage 'app'
                foreach ($file in $previousFiles) {
                    $key = $file.Replace('\','/')
                    $digest = (Get-FileHash -LiteralPath (Join-Path $RollbackCandidate $file)).Hash
                    if ($proof.files.$key -ne $digest) { throw "Rollback file mismatch: $key" }
                }
                foreach ($file in $candidateFiles) {
                    $key = $file.Replace('\','/')
                    $digest = (Get-FileHash -LiteralPath (Join-Path $source $file)).Hash
                    if ($proof.candidate.$key -ne $digest) { throw "Candidate file mismatch: $key" }
                }
                "已核对本次提交的负载目录及业务回退验收 $receipt"
            }
        }
        if (-not $RollbackCandidate -or $pin.compatible -cnotmatch '^[a-f0-9]{40}$' -or $previousOps) {
            throw 'The active version needs a tested compatible rollback package.'
        }
        $fallback = (Resolve-Path -LiteralPath $RollbackCandidate).Path
        $rollbackRoot = Join-Path $jobRoot 'rollback-app'
        $rollbackCommit = $pin.compatible
        Copy-ReleaseFiles $fallback $rollbackRoot $previousFiles
        $fallbackRequirements = (Get-Content -LiteralPath (Join-Path $rollbackRoot 'requirements-shared.txt') -Raw).Trim()
        if (($fallbackRequirements -replace "\s+",' ') -ne ($oldRequirements -replace "\s+",' ')) {
            throw 'Rollback runtime requirements do not match.'
        }
    }
}
function Get-LabHomeHash([string] $Directory, [switch] $Rollback) {
    $manifest = Join-Path $Directory 'build-support\nav-shell.json'
    $hashes = (Get-Content -Raw -Encoding UTF8 -LiteralPath $manifest | ConvertFrom-Json).public
    # Before V1.1.37 lab received the ordinary public homepage.
    if ($personal) {
        $expected = $hashes.personal
    } elseif ($Rollback -and $null -eq $hashes.PSObject.Properties['lab']) {
        $expected = $hashes.public
    } else {
        $expected = $hashes.lab
        if ($expected -eq $hashes.public) { throw 'The lab and public homepage hashes must differ.' }
    }
    if ($expected -isnot [string] -or $expected -notmatch '\A[0-9a-f]{64}\z') {
        throw 'Missing or invalid lab homepage hash in the navigation manifest.'
    }
    return $expected
}

# Use the exact file set for preflight and cutover. The embedded runtime also
# searches the live app directory, which must be excluded from this import.
$prepared = Join-Path $jobRoot 'candidate-app'
Copy-ReleaseFiles $source $prepared $candidateFiles
$null = Get-LabHomeHash $prepared
$preflight = @'
from pathlib import Path
import sys
live = Path(sys.argv[1]).resolve()
tree = Path.cwd()
sys.path[:] = [str(tree)] + [path for path in sys.path if Path(path).resolve() != live]
from serve_shared import make_app
make_app(None, tree / 'dist')
make_app(None, tree / 'dist', admin=True)
if len(sys.argv) == 3:
    import sqlite3
    from contextlib import closing
    from shared_store import WorkspaceStore, validate_workspace
    with closing(sqlite3.connect(Path(sys.argv[2]).as_uri() + '?mode=ro', uri=True)) as con:
        _, state = WorkspaceStore.read(con)
        validate_workspace(state)
'@
Push-Location -LiteralPath $prepared
try {
    & $python -B -X utf8 -c $preflight $app
    if ($LASTEXITCODE) { throw 'The packaged API failed preflight.' }
} finally {
    Pop-Location
}
"发布文件已核验 $prepared"

if ($run) { Copy-Item -LiteralPath $recordPath -Destination (Join-Path $jobRoot 'previous-run.json') }
Copy-ReleaseFiles $app $previous $previousFiles
$backup = Join-Path $jobRoot 'workspace.sqlite'
& $python -X utf8 $serve --db $db backup $backup
if ($LASTEXITCODE) { throw 'Workspace backup failed.' }
$before = (& $python -X utf8 $serve --db $backup status) | ConvertFrom-Json
if ($LASTEXITCODE -or $before.integrity -ne 'ok' -or $before.orphans -ne 0) { throw 'Workspace backup integrity failed.' }
"备份已核验 $backup"
if ($rollbackRoot -ne $previous) {
    # Keep previous-app byte-for-byte intact for forensics. The compatible
    # application was built and tested separately against the new format.
    Push-Location -LiteralPath $rollbackRoot
    try {
        & $python -B -X utf8 -c $preflight $app $backup
        if ($LASTEXITCODE) { throw 'Compatible rollback failed preflight.' }
    } finally {
        Pop-Location
    }
    "兼容回退包已核验 $rollbackCommit $rollbackRoot"
}
$originalWorkspace = if ($oldApi -and -not $personal) {
    Invoke-RestMethod -Uri "http://127.0.0.1:$oldAdminPort/api/workspace" -NoProxy -TimeoutSec 8
}

if ($previousOps) {
    $archive = Join-Path $jobRoot 'lab-ops-recovery'
    & $python -B -X utf8 (Join-Path $PSScriptRoot 'release_recovery.py') backup $db $opsProfile.root $archive
    if ($LASTEXITCODE) { throw 'Final archive or integrity verification failed.' }
    "旧版双库及对象已完整归档 $archive"
}

function Stop-Managed($process) {
    if ($process -and -not $process.HasExited) {
        Stop-Process -InputObject $process -Force
        if (-not $process.WaitForExit(7000)) { throw "Process $($process.Id) did not stop." }
    }
}

function Open-ReleasePage([string] $path) {
    for ($attempt = 0; ; $attempt++) {
        try {
            return [IO.File]::Open($path, 'Open', 'Read', 'Read')
        } catch [System.IO.IOException] {
            $code = $_.Exception.HResult -band 0xffff
            if ($code -notin 32,33 -or $attempt -ge 20) { throw }
            Start-Sleep -Milliseconds 150
        }
    }
}

function Start-Release([bool] $hasCatalog,[string] $binding) {
    $launcher = Join-Path $app $launcherFile
    $ports = @{EditorPort=$EditorPort; AdminPort=$AdminPort}
    if ($hasCatalog) { $ports.CatalogPort = $CatalogPort }
    # Keep the installed pages readable until the API has loaded them. The same
    # guard covers the old launcher if the health check triggers a rollback.
    $pages = [Collections.Generic.List[IO.FileStream]]::new()
    try {
        foreach ($page in (Get-ChildItem -LiteralPath (Join-Path $app 'dist') -Filter '*.html' -File)) {
            $pages.Add((Open-ReleasePage $page.FullName))
        }
        $output = & $launcher -PythonExe $python -CaddyExe $caddy -Database $db -GatewayHashFile $hashPath -Site $binding @ports
    } finally {
        foreach ($stream in $pages) { $stream.Dispose() }
    }
    $live = $output | Where-Object {$_.PSObject.Properties['ApiPid'] -and $_.PSObject.Properties['GatewayPid']} | Select-Object -Last 1
    if (-not $live) { throw 'The shared launcher did not return process IDs.' }
    $live
}

function Test-Release([string] $Address, $live, [bool] $hasCatalog, [switch] $Rollback) {
    $actualAdmin = [uri] $live.Administrator
    $expectedAdminPort = if ($hasCatalog) { $CatalogPort } else { $AdminPort }
    if ($actualAdmin.Host -ne '127.0.0.1' -or $actualAdmin.Port -ne $expectedAdminPort) {
        throw 'The launcher returned an unexpected admin endpoint.'
    }
    $admin = $actualAdmin.GetLeftPart([UriPartial]::Authority)
    # The launcher can return before Caddy starts listening, including on rollback.
    # Only retry a refused connection. Validate the first HTTP response unchanged.
    $startup = [Diagnostics.Stopwatch]::StartNew()
    for ($attempt = 0; ; $attempt++) {
        try {
            $guest = Invoke-WebRequest -Uri "$Address/" -SkipHttpErrorCheck -NoProxy -MaximumRedirection 0 -TimeoutSec 8
            break
        } catch {
            $cause = $_.Exception.GetBaseException()
            if ($cause -isnot [Net.Sockets.SocketException] -or
                $cause.SocketErrorCode -ne [Net.Sockets.SocketError]::ConnectionRefused -or
                $startup.Elapsed.TotalSeconds -ge 12 -or
                -not (Get-Process -Id $live.GatewayPid -ErrorAction SilentlyContinue)) { throw }
            if ($attempt -eq 0) { "等待网关开始监听" }
            Start-Sleep -Milliseconds 250
        }
    }
    if ($guest.StatusCode -ne 401 -or ($guest.Headers['X-Performance-LAB'] -join '') -ne 'shared-single-operator') {
        throw "The endpoint does not identify the Performance LAB gateway."
    }
    if ($live.DirectHttpSite) {
        # Never send the production password through a cleartext network hop.
        $plain = Invoke-WebRequest -Uri "$($live.DirectHttpSite)/" -SkipHttpErrorCheck -NoProxy -MaximumRedirection 0 -TimeoutSec 8
        if ($plain.StatusCode -ne 401 -or ($plain.Headers['X-Performance-LAB'] -join '') -ne 'shared-single-operator') {
            throw 'The additional HTTP endpoint must challenge clients before serving any workbench data.'
        }
    }
    if ($live.CompatHttpSite) {
        $compat = Invoke-WebRequest -Uri "$($live.CompatHttpSite)/index.html" -SkipHttpErrorCheck -NoProxy -MaximumRedirection 0 -TimeoutSec 8
        if ($compat.StatusCode -ne 401 -or ($compat.Headers['X-Performance-LAB'] -join '') -ne 'shared-single-operator') {
            throw 'The HTTP compatibility path must require authentication without redirecting.'
        }
    }
    if ($live.SuperAdmin) {
        $entry = Invoke-WebRequest -Uri "$Address/super-admin/login" -SkipHttpErrorCheck -NoProxy -MaximumRedirection 0 -TimeoutSec 8
        $protected = Invoke-WebRequest -Uri "$Address/super-admin/manage/api/workspace" -SkipHttpErrorCheck -NoProxy -MaximumRedirection 0 -TimeoutSec 8
        if ($entry.StatusCode -ne 200 -or $entry.Content -notmatch 'name="code"' -or $protected.StatusCode -ne 401) {
            throw 'Super administrator HTTPS login or authorization check failed.'
        }
        foreach ($endpoint in @($live.DirectHttpSite, $live.CompatHttpSite) | Where-Object { $_ }) {
            $blocked = Invoke-WebRequest -Uri "$endpoint/super-admin/login" -SkipHttpErrorCheck -NoProxy -MaximumRedirection 0 -TimeoutSec 8
            if ($blocked.StatusCode -ne 404) { throw 'Super administrator route is available over HTTP.' }
        }
    }
    foreach ($path in @('/ops/analysis','/ops/admin','/api/ops/session','/operations-admin.html')) {
        $retired = Invoke-WebRequest -Uri "$Address$path" -Headers $auth -SkipHttpErrorCheck -NoProxy -MaximumRedirection 0 -TimeoutSec 8
        if ($retired.StatusCode -ne 404) { throw 'Legacy public route still accessible.' }
    }
    foreach ($path in @('/ops/admin','/api/ops/admin/status','/ops/report-renderer.js')) {
        $retired = Invoke-WebRequest -Uri "$admin$path" -SkipHttpErrorCheck -NoProxy -MaximumRedirection 0 -TimeoutSec 8
        if ($retired.StatusCode -ne 404) { throw 'Legacy local route still accessible.' }
    }
    $editor = Invoke-WebRequest -Uri "$Address/" -Headers $auth -SkipHttpErrorCheck -NoProxy -MaximumRedirection 0 -TimeoutSec 8
    $denied = Invoke-WebRequest -Uri "$Address/admin.html" -Headers $auth -SkipHttpErrorCheck -NoProxy -MaximumRedirection 0 -TimeoutSec 8
    $local = Invoke-WebRequest -Uri $actualAdmin -SkipHttpErrorCheck -NoProxy -MaximumRedirection 0 -TimeoutSec 8
    $manifest = Join-Path $app 'build-support\nav-shell.json'
    if (-not $Rollback -or (Test-Path -LiteralPath $manifest -PathType Leaf)) {
        $expectedHash = Get-LabHomeHash $app -Rollback:$Rollback
        $bytes = $editor.RawContentStream.ToArray()
        if ($personal) {
            if (-not $live.Personal -or -not $live.SuperAdmin) { throw 'Personal identity gateway is missing.' }
            $login = Invoke-WebRequest -Uri "$Address/member/login" -SkipHttpErrorCheck -NoProxy -MaximumRedirection 0 -TimeoutSec 8
            $protected = Invoke-WebRequest -Uri "$Address/member/api/workspace" -SkipHttpErrorCheck -NoProxy -MaximumRedirection 0 -TimeoutSec 8
            if ($login.StatusCode -ne 200 -or $protected.StatusCode -ne 401) { throw 'Personal routing failed.' }
            $dynamic = [regex]'<body data-team="[^"]+" data-lab-api="" data-lab-csrf="[a-z0-9.]+" '
            $page = [Text.Encoding]::UTF8.GetString($bytes)
            if ($dynamic.Matches($page).Count -ne 1) { throw 'Shared identity metadata is missing.' }
            $bytes = [Text.Encoding]::UTF8.GetBytes($dynamic.Replace($page, '<body ', 1))
        }
        $actualHash = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($bytes))
        $matchesBuild = $actualHash -ieq $expectedHash
    } else {
        # A rollback may start a version predating role-specific shells.
        $body = '<body data-shared-lab="public">'
        $expectedPage = ([regex]'<body>').Replace([IO.File]::ReadAllText((Join-Path $app 'dist\index.html')), $body, 1)
        $matchesBuild = $editor.Content -ceq $expectedPage
    }
    $expectedLocal = if ($personal) { 403 } else { 200 }
    if ($editor.StatusCode -ne 200 -or -not $matchesBuild -or $denied.StatusCode -ne 404 -or $local.StatusCode -ne $expectedLocal) {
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
            ($liveWorkspace.workspace | ConvertTo-Json -Depth 95 -Compress) -cne ($originalWorkspace.workspace | ConvertTo-Json -Depth 95 -Compress)) {
            throw 'The application changed the existing workspace during the switch.'
        }
    }
    "验证成功 $Address · 工作区修订 $($after.revision)"
}

function Save-Release($live, [string] $revision) {
    $live | Add-Member NoteProperty Commit $revision -Force
    $live | Add-Member NoteProperty Backup $backup -Force
    $live | Add-Member NoteProperty DeployedAt (Get-Date).ToString('o') -Force
    $live | Add-Member NoteProperty PreviousApp $rollbackRoot -Force
    $live | Add-Member NoteProperty PreviousCommit $rollbackCommit -Force
    $live | Add-Member NoteProperty ArchivedApp $previous -Force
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
    Install-ReleaseFiles $prepared $candidateFiles
    $newRun = Start-Release $newHasCatalog $Site
    if ($newRun.DirectHttpSite -ne $directSite) { throw 'Unexpected HTTP gateway configuration.' }
    if ($newRun.CompatHttpSite -ne $compatSite) { throw 'Unexpected HTTP compatibility configuration.' }
    Test-Release $PublicUrl $newRun $newHasCatalog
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
        # The last combined version supports LAB-only mode without its optional pages.
        # Never reactivate its old services during an application rollback.
        $rollbackFiles = @($previousFiles | Where-Object { $_ -notin $opsFiles })
        Install-ReleaseFiles $rollbackRoot $rollbackFiles
        $restored = Start-Release $oldHasCatalog $oldSite
        Test-Release $oldAddress $restored $oldHasCatalog -Rollback
        Save-Release $restored $rollbackCommit
        "应用回退成功，SQLite 保持原工作区"
    }
    throw $cause
}
