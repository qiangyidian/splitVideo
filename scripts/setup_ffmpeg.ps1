param(
  [string]$Root = ""
)

$resolvedRoot = $Root
if ($null -eq $resolvedRoot) {
  $resolvedRoot = ""
}
$resolvedRoot = $resolvedRoot.Trim('"')
if ([string]::IsNullOrWhiteSpace($resolvedRoot)) {
  $resolvedRoot = (Get-Location).Path
}
if (-not (Test-Path -LiteralPath $resolvedRoot)) {
  $resolvedRoot = Split-Path -Parent $PSScriptRoot
}

$rootPath = (Resolve-Path -LiteralPath $resolvedRoot).Path
$toolsDir = Join-Path $rootPath "tools"
$ffmpegDir = Join-Path $toolsDir "ffmpeg"
$ffmpegBin = Join-Path $ffmpegDir "bin"
$ffmpegExe = Join-Path $ffmpegBin "ffmpeg.exe"

if (Test-Path $ffmpegExe) {
  Write-Host "ffmpeg already present."
  exit 0
}

$null = New-Item -ItemType Directory -Force -Path $toolsDir
$tempZip = Join-Path $env:TEMP "ffmpeg-release-essentials.zip"
$url = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"

Write-Host "Downloading ffmpeg..."
Invoke-WebRequest -Uri $url -OutFile $tempZip

if (Test-Path $ffmpegDir) {
  Remove-Item $ffmpegDir -Recurse -Force
}

Write-Host "Extracting..."
Expand-Archive -Path $tempZip -DestinationPath $toolsDir -Force

$extracted = Get-ChildItem -Path $toolsDir -Directory |
  Where-Object { $_.Name -like "ffmpeg-*" } |
  Sort-Object LastWriteTime -Descending |
  Select-Object -First 1

if (-not $extracted) {
  throw "ffmpeg archive not found after extraction."
}

if (Test-Path $ffmpegDir) {
  Remove-Item $ffmpegDir -Recurse -Force
}

Rename-Item -Path $extracted.FullName -NewName "ffmpeg" -Force

if (-not (Test-Path $ffmpegExe)) {
  throw "ffmpeg.exe not found after setup."
}

Write-Host "ffmpeg ready at $ffmpegBin"
