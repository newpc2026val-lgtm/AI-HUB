param([switch]$PublicRuntime)
$ErrorActionPreference="Stop"
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
$compiler=Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
if (!(Test-Path -LiteralPath $compiler)){throw 'Windows .NET Framework 4.x x64 compiler is required'}
$env:TEMP=(Resolve-Path -LiteralPath 'bin').Path
$env:TMP=$env:TEMP
if ($PublicRuntime) {$profileArg=@("/define:HUB_PUBLIC_RUNTIME")} else {$profileArg=@()}
& $compiler @profileArg /nologo /target:winexe /platform:x64 /optimize+ /codepage:65001 /win32icon:desktop\hub.ico /win32manifest:desktop\app.manifest /r:System.Windows.Forms.dll /r:System.Drawing.dll '/out:bin\AI Sync Hub Core.exe' desktop\Interop.cs desktop\HubWindow.cs
if ($LASTEXITCODE){throw 'Window compilation failed'}
