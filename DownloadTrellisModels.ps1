<#
.SYNOPSIS
Downloads the five TRELLIS.2 weight files (about 8.4 GB) into a private folder and checks their SHA-256.
.DESCRIPTION
Verifies files in the private model store. Downloads missing TRELLIS.2, DINOv3 and
BiRefNet files from Hugging Face and resumes partial downloads. Concept and Pixal3D
weights are separate. Set ASSETGEN_MODELS to use an existing model store.
.PARAMETER Tools
Root for the private model store. Defaults to ASSETGEN_TOOLS or %LOCALAPPDATA%\AssetGen.
#>
[CmdletBinding()]
param(
    [string] $Tools = $(if ($env:ASSETGEN_TOOLS) { $env:ASSETGEN_TOOLS }
        elseif ($env:FORCAFE_TOOLS) { $env:FORCAFE_TOOLS }
        else { Join-Path $env:LOCALAPPDATA 'AssetGen' })
)

$ErrorActionPreference = 'Stop'
$manifest = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'config/trellis_manifest.json') -Raw | ConvertFrom-Json
$models = Join-Path $Tools 'comfy-models'

if (-not $PSBoundParameters.ContainsKey('Tools')) {
    $legacy = Join-Path $env:LOCALAPPDATA 'ForCafeTools/comfy-models'
    if ($env:ASSETGEN_MODELS) { $models = $env:ASSETGEN_MODELS }
    elseif ($env:FORCAFE_MODELS) { $models = $env:FORCAFE_MODELS }
    elseif (($Tools -eq (Join-Path $env:LOCALAPPDATA 'AssetGen')) -and
            -not (Test-Path -LiteralPath $models) -and (Test-Path -LiteralPath $legacy)) {
        $models = $legacy
    }
}

foreach ($item in $manifest) {
    $folder, $name = $item.file -split '/', 2
    $targetDir = Join-Path $models $folder
    [void] (New-Item -ItemType Directory -Force -Path $targetDir)
    $target = Join-Path $targetDir $name
    $complete = (Test-Path -LiteralPath $target) -and ((Get-Item -LiteralPath $target).Length -eq $item.bytes)
    if (-not $complete) {
        $url = "https://huggingface.co/$($item.repo)/resolve/main/$($item.file)"
        Write-Host ("Downloading {0} ({1:N2} GB)" -f $item.file, ($item.bytes / 1GB))
        & curl.exe --location --fail --silent --show-error --retry 5 --retry-delay 5 -C - -o $target $url
        if ($LASTEXITCODE -ne 0) { throw "Download failed for $($item.file) (curl exit code $LASTEXITCODE)" }
    }
    $actual = (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actual -ne $item.sha256) { throw "Checksum mismatch for $($item.file). Delete it and run again." }
    Write-Host ("Verified {0}" -f $item.file)
}
Write-Host "All TRELLIS.2 files are present and verified in $models"
