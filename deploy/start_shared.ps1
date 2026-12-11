[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string] $PythonExe,
    [Parameter(Mandatory)] [string] $CaddyExe,
    [Parameter(Mandatory)] [string] $Database,
    [Parameter(Mandatory)] [string] $GatewayHashFile,
    [string] $Site = 'http://:8080',
    [int] $EditorPort = 8766,
    [int] $AdminPort = 8767,
    [int] $CatalogPort = 8768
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
$env:XDG_DATA_HOME = Join-Path $privateDirectory 'caddy-data'
$opsArguments = ''
if (Test-Path -LiteralPath (Join-Path $appRoot 'dist\operations-admin.html')) {
    $configuration = Get-Content -Raw -Encoding UTF8 -LiteralPath (Join-Path $privateDirectory 'ops-runtime.json') | ConvertFrom-Json
    $paths = @{}
    foreach ($field in @('root','package','python','node','browser','gatewayTokenFile','writeTokenFile')) {
        $paths[$field] = (Resolve-Path -LiteralPath $configuration.$field -ErrorAction Stop).Path
    }
    foreach ($field in @('root','package','gatewayTokenFile','writeTokenFile')) {
        if ($paths[$field].StartsWith($appRoot + '\',[StringComparison]::OrdinalIgnoreCase)) { throw 'OPS private assets must be outside the application.' }
    }
    if (-not (Test-Path -LiteralPath (Join-Path $paths.root 'ops.sqlite') -PathType Leaf)) { throw 'OPS database not provisioned.' }
    $env:OPS_GATEWAY_TOKEN = [IO.File]::ReadAllText($paths.gatewayTokenFile).Trim()
    $env:OPS_WRITE_TOKEN = [IO.File]::ReadAllText($paths.writeTokenFile).Trim()
    if ($env:OPS_GATEWAY_TOKEN -notmatch '^[A-Za-z0-9_-]{32,128}$' -or $env:OPS_WRITE_TOKEN -notmatch '^[A-Za-z0-9_-]{32,128}$' -or $env:OPS_GATEWAY_TOKEN -ceq $env:OPS_WRITE_TOKEN) { throw 'OPS requires distinct private gateway and CSRF secrets.' }
    $opsArguments = ' --ops-root "{0}" --ops-package "{1}" --ops-python "{2}" --ops-node "{3}" --ops-browser "{4}"' -f $paths.root,$paths.package,$paths.python,$paths.node,$paths.browser
}
$legacyRedirect = Join-Path $privateDirectory 'ops-http-redirect.caddy'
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
    $apiArgs += $opsArguments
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
    Remove-Item Env:\OPS_GATEWAY_TOKEN,Env:\OPS_WRITE_TOKEN,Env:\LAB_TLS_CONFIG_IMPORT,Env:\LAB_TLS_GLOBAL_IMPORT,Env:\LAB_LEGACY_REDIRECT_IMPORT -ErrorAction SilentlyContinue
    Remove-Item Env:\LAB_GATEWAY_HASH -ErrorAction SilentlyContinue
    Remove-Item Env:\LAB_GUEST_AUTH_IMPORT -ErrorAction SilentlyContinue
}
