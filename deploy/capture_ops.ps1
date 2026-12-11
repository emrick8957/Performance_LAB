[CmdletBinding()]
param([string]$Entry,[string]$Profile,[string]$Browser,[string]$Out,[string[]]$Archive)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Windows.Forms
function Choose-File([string]$Title,[string]$Filter,[bool]$Multi=$false) {
    $dlg=New-Object System.Windows.Forms.OpenFileDialog
    $dlg.Title=$Title
    $dlg.Filter=$Filter
    $dlg.Multiselect=$Multi
    try { if ($dlg.ShowDialog() -eq 'OK') { return $dlg.FileNames } } finally { $dlg.Dispose() }
}
if (-not $Entry) { $Entry=Choose-File '选择以前实际打开的运营报告 HTML' 'HTML|*.html;*.htm' }
if (-not $Entry) { return }
if (-not $Browser) {
    $answer=[Windows.Forms.MessageBox]::Show('以前使用 Microsoft Edge 吗？选择“否”将使用 Google Chrome。','选择原浏览器','YesNoCancel')
    if ($answer -eq 'Cancel') { return }
    $relative=if ($answer -eq 'Yes') {'Microsoft\Edge\Application\msedge.exe'} else {'Google\Chrome\Application\chrome.exe'}
    $Browser=@($env:ProgramFiles,[Environment]::GetEnvironmentVariable('ProgramFiles(x86)'),$env:LOCALAPPDATA) | ForEach-Object {Join-Path $_ $relative} | Where-Object {Test-Path -LiteralPath $_} | Select-Object -First 1
    if (-not $Browser) { $Browser=Choose-File '选择原浏览器程序' '程序|*.exe' }
}
if (-not $Profile) {
    $parent=if ([IO.Path]::GetFileName($Browser) -eq 'msedge.exe') {'Microsoft\Edge\User Data'} else {'Google\Chrome\User Data'}
    $dlg=New-Object Windows.Forms.FolderBrowserDialog
    $dlg.Description='选择实际使用的 Profile 目录（例如 Default 或 Profile 1）。浏览器的“版本”页可查看个人资料路径。'
    $dlg.SelectedPath=Join-Path (Join-Path $env:LOCALAPPDATA $parent) 'Default'
    try { if($dlg.ShowDialog() -ne 'OK'){return};$Profile=$dlg.SelectedPath } finally {$dlg.Dispose()}
}
if (-not $PSBoundParameters.ContainsKey('Archive')) { $Archive=@(Choose-File '可多选以前导出的报告、归档或备份，没有请按取消' '归档及备份|*.html;*.htm;*.zip;*.json;*.png;*.pdf|所有文件|*.*' $true) }
if (-not $Out) { $Out=Join-Path ([Environment]::GetFolderPath('Desktop')) ('OPS迁移资料-'+(Get-Date -Format 'yyyyMMdd-HHmmss')) }
$arguments=@('-B','-X','utf8',(Join-Path $PSScriptRoot 'capture_workspace.py'),'--entry',$Entry,'--profile',$Profile,'--browser',$Browser,'--out',$Out)
foreach($item in $Archive) {if($item){$arguments+=@('--archive',$item)}}
& (Join-Path $PSScriptRoot 'runtime\python.exe') @arguments
if($LASTEXITCODE){throw '提取失败，请保留错误信息，核对原入口和浏览器目录。'}
Add-Type -AssemblyName System.IO.Compression.FileSystem
[IO.Compression.ZipFile]::CreateFromDirectory($Out,($Out+'.zip'))
Write-Output ('请通过私有渠道交付 '+$Out+'.zip')
