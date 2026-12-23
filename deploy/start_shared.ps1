[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string] $PythonExe,
    [Parameter(Mandatory)] [string] $CaddyExe,
    [Parameter(Mandatory)] [string] $Database,
    [Parameter(Mandatory)] [string] $GatewayHashFile,
    [string] $Site = 'http://:8080',
    [int] $EditorPort = 8766,
    [int] $AdminPort = 8767,
    [int] $CatalogPort = 8768,
    [switch] $Personal
)

$ErrorActionPreference = 'Stop'
$appRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$pythonPath = (Resolve-Path -LiteralPath $PythonExe).Path
$caddyPath = (Resolve-Path -LiteralPath $CaddyExe).Path
$dbPath = (Resolve-Path -LiteralPath $Database).Path
$configPath = Join-Path $PSScriptRoot 'Caddyfile'
$hash = (Get-Content -LiteralPath $GatewayHashFile -Raw).Trim()
if ($hash -notmatch '^\$2[aby]\$\d\d\$[./A-Za-z0-9]{53}$') {
    throw 'GatewayHashFile must contain a Caddy bcrypt hash.'
}
if ((@($EditorPort, $AdminPort, $CatalogPort) | Sort-Object -Unique).Count -ne 3) {
    throw 'The shared, local workbench and administrator listeners require separate ports.'
}

$logs = Join-Path (Split-Path -Parent $dbPath) ('logs-' + [guid]::NewGuid().ToString('N').Substring(0,8))
[IO.Directory]::CreateDirectory($logs) | Out-Null
$env:LAB_SITE = $Site
$env:LAB_GATEWAY_HASH = $hash
$guestAuth = Join-Path (Split-Path -Parent $dbPath) 'guest-account.caddy'
$env:LAB_GUEST_AUTH_IMPORT = if (Test-Path -LiteralPath $guestAuth -PathType Leaf) { $guestAuth } else { 'guest-account-disabled-*.caddy' }
$env:LAB_EDITOR_PORT = [string] $EditorPort
$env:XDG_CONFIG_HOME = Join-Path $logs 'caddy-config'
$privateDirectory = Split-Path -Parent $dbPath
$directHttp = Join-Path $privateDirectory 'lab-http.caddy'
$directSite = $null
$env:LAB_HTTP_ACCESS_IMPORT = 'http-access-disabled-*.caddy'
if ($Site -match '^https://' -and (Test-Path -LiteralPath $directHttp -PathType Leaf)) {
    $directSite = 'http://' + ([uri]$Site).Host
    $entry = (Get-Content -LiteralPath $directHttp -Raw -Encoding UTF8).Trim() -replace '\s+', ' '
    if ($entry -cne "$directSite { import lab_workbench }") {
        throw 'The optional HTTP entry must use the HTTPS hostname and the same authenticated workbench.'
    }
    $env:LAB_HTTP_ACCESS_IMPORT = $directHttp
}
$env:XDG_DATA_HOME = Join-Path $privateDirectory 'caddy-data'
$legacyRedirect = Join-Path $privateDirectory 'ops-http-redirect.caddy'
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
$env:LAB_LEGACY_REDIRECT_IMPORT = if ($Site -match '^https://' -and (Test-Path -LiteralPath $legacyRedirect -PathType Leaf)) {$legacyRedirect} else {'redirect-not-configured-*.caddy'}
$tlsGlobal = Join-Path $privateDirectory 'ops-tls-global.caddy'
$env:LAB_TLS_GLOBAL_IMPORT = if (Test-Path -LiteralPath $tlsGlobal -PathType Leaf) {$tlsGlobal} else {'tls-global-not-configured-*.caddy'}
$tlsFile = Join-Path $privateDirectory 'ops-tls.caddy'
$env:LAB_TLS_CONFIG_IMPORT = if (Test-Path -LiteralPath $tlsFile -PathType Leaf) {$tlsFile} else {'tls-not-configured-*.caddy'}

& $caddyPath validate --config $configPath --adapter caddyfile
if ($LASTEXITCODE) { throw 'Caddy configuration validation failed.' }

$api = $null
$gateway = $null
try {
    $apiArgs = '"{0}" --db "{1}" serve --editor-port {2} --admin-port {3} --catalog-port {4}' -f (Join-Path $appRoot 'serve_shared.py'), $dbPath, $EditorPort, $AdminPort, $CatalogPort
    $superAdminSite = $null
    if ($Site -match '^https://' -and (Test-Path -LiteralPath (Join-Path $privateDirectory 'super-admin\access.sqlite') -PathType Leaf)) {
        $apiArgs += ' --super-admin-origin "{0}"' -f $Site
        $superAdminSite = $Site + '/super-admin/'
    }
    if ($Personal) {
        if (-not $superAdminSite) { throw 'Personal accounts require a provisioned HTTPS administrator.' }
        $running = Get-CimInstance Win32_Process -Filter "Name='python.exe' or Name='pythonw.exe'" |
            Where-Object { $_.CommandLine -and $_.CommandLine.Contains($dbPath, [StringComparison]::OrdinalIgnoreCase) -and $_.CommandLine -match '\sserve(\s|$)' }
        if ($running) { throw 'Drain and stop the previous workspace process before enabling personal accounts.' }
        $apiArgs += ' --personal'
    }
    $api = Start-Process -FilePath $pythonPath -ArgumentList $apiArgs -WorkingDirectory $appRoot -PassThru -WindowStyle Hidden -RedirectStandardOutput (Join-Path $logs 'api.log') -RedirectStandardError (Join-Path $logs 'api-error.log')
    $ready = $false
    foreach ($attempt in 1..180) {
        if ($api.HasExited) { break }
        try {
            $ready = (Invoke-RestMethod -Uri "http://127.0.0.1:$CatalogPort/healthz" -TimeoutSec 1).status -eq 'ok'
            if ($ready) { break }
        } catch {}
        Start-Sleep -Milliseconds 150
    }
    if (-not $ready) { throw "API did not start. See $logs." }
    $caddyArgs = 'run --config "{0}" --adapter caddyfile' -f $configPath
    $gateway = Start-Process -FilePath $caddyPath -ArgumentList $caddyArgs -WorkingDirectory $appRoot -PassThru -WindowStyle Hidden -RedirectStandardOutput (Join-Path $logs 'caddy.log') -RedirectStandardError (Join-Path $logs 'caddy-error.log')
    if ($gateway.WaitForExit(700)) { throw "Caddy did not start. See $logs." }
    [pscustomobject] @{
        Site = $Site
        SuperAdmin = $superAdminSite
        Personal = Test-Path -LiteralPath "$dbPath.team-private" -PathType Container
        Members = if (Test-Path -LiteralPath "$dbPath.team-private" -PathType Container) { $Site + '/member/login' }
        DirectHttpSite = $directSite
        CompatHttpSite = $env:LAB_HTTP_COMPAT_SITE
        Administrator = "http://127.0.0.1:$CatalogPort/admin.html"
        LocalWorkbench = "http://127.0.0.1:$AdminPort/index.html"
        ApiPid = $api.Id
        GatewayPid = $gateway.Id
        Logs = $logs
    }
} catch {
    if ($gateway -and -not $gateway.HasExited) { $gateway.Kill() }
    if ($api -and -not $api.HasExited) { $api.Kill() }
    throw
} finally {
    Remove-Item Env:\LAB_HTTP_ACCESS_IMPORT -ErrorAction SilentlyContinue
    Remove-Item Env:\LAB_HTTP_COMPAT_IMPORT,Env:\LAB_HTTP_COMPAT_SITE -ErrorAction SilentlyContinue
    Remove-Item Env:\LAB_TLS_CONFIG_IMPORT,Env:\LAB_TLS_GLOBAL_IMPORT,Env:\LAB_LEGACY_REDIRECT_IMPORT -ErrorAction SilentlyContinue
    Remove-Item Env:\LAB_GATEWAY_HASH -ErrorAction SilentlyContinue
    Remove-Item Env:\LAB_GUEST_AUTH_IMPORT -ErrorAction SilentlyContinue
}
