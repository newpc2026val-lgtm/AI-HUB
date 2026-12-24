[CmdletBinding()]
param(
 [string]$PythonArchive, [string]$WebViewPackage, [string]$FontDirectory,
 [switch]$Download, [switch]$Verify
)
# Build a clean x64 source checkout. No admin, PATH changes, pip or installer.
# Official upstream packages only; active Hub runtime is never replaced.
$ErrorActionPreference='Stop'
Set-StrictMode -Version 2
$root=[IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$bin=Join-Path $root 'bin'
function Assert-Plain([string]$path) {
 $p=[IO.Path]::GetFullPath($path)
 while ($p) {
  if ([IO.File]::Exists($p) -or [IO.Directory]::Exists($p)) {
   $item=Get-Item -Force -LiteralPath $p
   if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Refusing a reparse path.' }
  }
  $parent=[IO.Directory]::GetParent($p)
  if (!$parent) { break }; $p=$parent.FullName
 }
}
function Assert-Hash([string]$path,[string]$expected,[long]$length) {
 Assert-Plain $path
 $file=Get-Item -LiteralPath $path
 if ($file.PSIsContainer -or ($length -ge 0 -and $file.Length -ne $length) -or
  (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $expected) {
  throw ('Unexpected bytes for '+$file.Name)
 }
}
function Need-Package([string]$source,[string]$uri,[string]$name,[string]$sha,[long]$len) {
 if ($source) { $p=(Resolve-Path -LiteralPath $source).Path }
 elseif ($Download) {
  $p=Join-Path $work $name
  Write-Host "Downloading verified prerequisite: $name"
  $null=Invoke-WebRequest -UseBasicParsing -Uri $uri -OutFile $p -TimeoutSec 120
 }
 else { throw 'Pass both local package paths, or explicitly use -Download for the pinned upstream packages.' }
 Assert-Hash $p $sha $len
 return $p
}
Assert-Plain $root
if (![Environment]::Is64BitOperatingSystem) {throw 'Windows x64 is required.'}
if (Test-Path -LiteralPath $bin) {throw 'Refusing an existing bin directory. Use a fresh, source-only checkout.'}
if (Test-Path -LiteralPath (Join-Path $root 'runtime')) {throw 'Refusing an existing Hub runtime. Use a fresh checkout.'}
$lock=Join-Path $root 'desktop/runtime-public.lock.json'
Assert-Hash $lock '1a8f5e3df7828230c88f583558be67fecfde14a6764636c1ed039134659407f6' -1
$windir=[Environment]::GetFolderPath('Windows')
$compiler=Join-Path $windir 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
$tar=Join-Path $windir 'System32/tar.exe'
if (!(Test-Path -LiteralPath $compiler) -or !(Test-Path -LiteralPath $tar)) {throw 'Windows tar and .NET Framework 4.x x64 compiler are required.'}
$out=Join-Path $root 'out'
Assert-Plain $out
if (!(Test-Path -LiteralPath $out)) {$null=New-Item -ItemType Directory -Path $out}
$work=Join-Path $out ('bootstrap-'+[Guid]::NewGuid().ToString('N'))
$null=New-Item -ItemType Directory -Path $work
$oldTmp=$env:TMP; $oldTemp=$env:TEMP; $oldProgress=$ProgressPreference
$ProgressPreference='SilentlyContinue'
Push-Location -LiteralPath $root
try {
 $archive=Need-Package $PythonArchive 'https://github.com/astral-sh/python-build-standalone/releases/download/20260610/cpython-3.11.15%2B20260610-x86_64-pc-windows-msvc-install_only_stripped.tar.gz' 'python.tar.gz' 'f081a733b4e7ba0e5e5e12d533b3c795dbef3ecbebf92f0b4202e5329bf7c8ab' 25675175
 $sdk=Need-Package $WebViewPackage 'https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/1.0.2903.40/microsoft.web.webview2.1.0.2903.40.nupkg' 'webview2.nupkg' 'ef128016dd1e51c59178c827ed5b8aa3322c57afa8675d930f8109505542ad74' 8769233
 # Validate all member names and types before unpacking this pinned distribution.
 $names=@(& $tar -tzf $archive)
 if ($LASTEXITCODE -or !$names.Count -or $names.Count -gt 20000) {throw 'Unexpected Python archive inventory.'}
 foreach ($n in $names) {
  if ($n -notmatch '^python(?:/|$)' -or $n -match '(^|/)\.\.(/|$)|[\\:]|[\x00-\x1f]') {throw 'Unsafe Python archive member.'}
 }
 $kinds=@(& $tar -tvzf $archive)
 if ($LASTEXITCODE -or $kinds.Count -ne $names.Count) {throw 'Cannot verify Python archive types.'}
 foreach ($line in $kinds) {if($line -notmatch '^[-d]') {throw 'Unexpected link or special archive member.'}}
 & $tar -xzf $archive -C $work
 if ($LASTEXITCODE) {throw 'Python extraction failed.'}
 $py=Join-Path $work 'python/python.exe'
 Assert-Hash $py '749a54c7896d14138d74c6e35f89cb4f8fb1c59d1dd6ddaeaa8107b2a8e0aba2' -1
 Add-Type -AssemblyName System.IO.Compression.FileSystem
 $z=[IO.Compression.ZipFile]::OpenRead($sdk)
 try {
  foreach ($entry in @(@('runtimes/win-x64/native/WebView2Loader.dll','WebView2Loader.dll'),@('LICENSE.txt','WebView2-LICENSE.txt'))) {
   $hits=@($z.Entries | Where-Object { $_.FullName -ceq $entry[0] })
   if ($hits.Count -ne 1 -or $hits[0].Length -gt 1048576) {throw ('Unexpected NuGet entry: '+$entry[0])}
   [IO.Compression.ZipFileExtensions]::ExtractToFile($hits[0],(Join-Path $work $entry[1]),$false)
  }
 } finally {$z.Dispose()}
 $dll=Join-Path $work 'WebView2Loader.dll'
 Assert-Hash $dll '462b36fd1be6ca9f7563466a89e57c41ef4a4def3e0a84fa885d203aea4a3aaf' 165968
 Assert-Hash (Join-Path $work 'WebView2-LICENSE.txt') '0af8f1b807512aae39c2ac1aa4d0cae65cabecb6fd554b8439a5162a0d6eca55' -1
 $sig=Get-AuthenticodeSignature -LiteralPath $dll
 if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch 'Microsoft Corporation') {throw 'Microsoft WebView2 signature did not validate.'}
 $fdir=Join-Path $root 'core/fonts'
 Assert-Plain $fdir
 if (!(Test-Path -LiteralPath $fdir)) { $null=New-Item -ItemType Directory -Path $fdir }
 $fonts=Get-Content -LiteralPath (Join-Path $root 'core/font-sources.json') -Raw -Encoding UTF8 | ConvertFrom-Json
 if (@($fonts.files).Count -ne 4) {throw 'Expected four pinned Inter fonts.'}
 foreach ($row in $fonts.files) {
  if ($row.file -notmatch '^inter-(cyr|cyrext|lat|latext)\.woff2$' -or $row.url -notmatch '^https://fonts\.gstatic\.com/s/inter/v18/[A-Za-z0-9_.-]+$') {throw 'Invalid font release source.'}
  $dest=Join-Path $fdir $row.file
  if (Test-Path -LiteralPath $dest) { Assert-Hash $dest $row.sha256 $row.bytes; continue }
  $source=if ($FontDirectory) { Join-Path $FontDirectory $row.file } else { '' }
  $font=Need-Package $source $row.url $row.file $row.sha256 $row.bytes
  [IO.File]::Copy($font,$dest,$false)
 }
 & $py -I -S -B (Join-Path $root 'tools/source_assets.py')
 if ($LASTEXITCODE) {throw 'Source asset reconstruction failed.'}
 & $py -I -S -B (Join-Path $root 'tools/runtime.py') --public $dll
 if ($LASTEXITCODE) {throw 'Runtime did not match its official bytes and local lock.'}
 Copy-Item -LiteralPath (Join-Path $work 'WebView2-LICENSE.txt') -Destination (Join-Path $bin 'WebView2-LICENSE.txt') -ErrorAction Stop
 & (Join-Path $root 'tools/build.ps1') -PublicRuntime
 if ($LASTEXITCODE -or !(Test-Path -LiteralPath (Join-Path $bin 'AI Sync Hub Core.exe'))) {throw 'Desktop build failed.'}
 if ($Verify) {
  & (Join-Path $root 'Verify.cmd') --quiet
  if ($LASTEXITCODE) {throw 'Synthetic Windows verification failed.'}
 }
 Write-Output 'Source checkout built with 23 pinned runtime files. No model providers used.'
} finally {
 Pop-Location
 $env:TEMP=$oldTemp;$env:TMP=$oldTmp;$ProgressPreference=$oldProgress
 $full=[IO.Path]::GetFullPath($work)
 $parent=[IO.Path]::GetDirectoryName($full)
 if ($parent -ieq [IO.Path]::GetFullPath($out) -and [IO.Path]::GetFileName($full) -match '^bootstrap-[a-f0-9]{32}$' -and (Test-Path -LiteralPath $full)) {
  Assert-Plain $full
  Remove-Item -LiteralPath $full -Recurse -Force -ErrorAction Stop
 }
}
