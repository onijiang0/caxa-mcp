#Requires -Version 7.0
[CmdletBinding()]
param([Parameter(Mandatory)][string]$OutputPath)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).ProviderPath
$output = [IO.Path]::GetFullPath($OutputPath, (Get-Location).ProviderPath)
if ([IO.Path]::GetExtension($output) -ine '.zip' -or (Test-Path -LiteralPath $output)) {
    throw 'Specify a new ZIP output file.'
}
if (!(Test-Path -LiteralPath (Split-Path -Parent $output) -PathType Container)) {
    throw 'Create the output directory first.'
}
$python = (Resolve-Path -LiteralPath (Join-Path $root '.venv/Scripts/python.exe')).ProviderPath
$crxCandidates = @(
    (Join-Path $root 'build/native-2025-candidate/CaxaNativeControl.crx'),
    (Join-Path $root 'build/native-2027-candidate/CaxaNativeControl.crx')
)
$crxPath = $crxCandidates | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
if (!$crxPath) { throw 'No candidate CRX found under build/native-2025-candidate or build/native-2027-candidate.' }
$crx = (Resolve-Path -LiteralPath $crxPath).ProviderPath
$binary = [Text.Encoding]::ASCII.GetString([IO.File]::ReadAllBytes($crx))
if (!$binary.Contains('draw_copy') -or !$binary.Contains('inspect_profile_copy') -or !$binary.Contains('draft_annotations') -or !$binary.Contains('explicit_clear') `
    -or !$binary.Contains('inspect_paper_copy') -or !$binary.Contains('plot_pdf_copy') `
    -or !$binary.Contains('plot_original_guard') -or !$binary.Contains('edit_text_copy') -or !$binary.Contains('inspect_pages_copy') `
    -or !$binary.Contains('replace_title_copy') -or !$binary.Contains('transform_copy') -or !$binary.Contains('convert_version_copy') `
    -or !$binary.Contains('conversion_page_inventory') -or !$binary.Contains('plot_recovery_v2') `
    -or !$binary.Contains('inspect_title_copy') -or !$binary.Contains('profile_xy_guard')) {
    throw 'CRX lacks required drawing operations. Build the 1.5 candidate before packaging.'
}
$uv = (Get-Command uv -CommandType Application | Select-Object -First 1).Source

Push-Location -LiteralPath $root
try {
    $commit = git rev-parse HEAD
    if ($LASTEXITCODE) { throw 'Cannot identify the source commit.' }
    git diff --quiet HEAD -- server.py caxa_mcp pyproject.toml native packaging examples/engineering-rules.json
    if ($LASTEXITCODE) { throw 'Package a committed server and CRX build; runtime sources differ from HEAD.' }

    $pins = & $uv --no-config pip freeze --python $python | Where-Object { $_ -match '^[a-zA-Z0-9._-]+==\S+$' -and $_ -notmatch '^caxa[-_]mcp==' }
    if ($LASTEXITCODE -or !$pins) { throw 'Cannot read dependency versions from .venv.' }
    foreach ($name in 'mcp', 'ezdxf', 'ezexb', 'pillow', 'pywin32') {
        if (!($pins -match "^$name==")) { throw "Runtime dependency is missing from .venv: $name" }
    }

    $build = (Resolve-Path -LiteralPath 'build').ProviderPath
    if ((Get-Item -LiteralPath $build).Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw 'The packaging build directory must be local to the checkout, not a link.'
    }
    $staging = Join-Path $build ('portable-' + [Guid]::NewGuid().ToString('N'))
    $bundle = Join-Path $staging 'CAXA-MCP-Portable'
    $runtime = Join-Path $bundle 'runtime'
    $appZip = Join-Path $staging 'app.zip'
    $embedZip = Join-Path $staging 'python-embed.zip'
    $wheelTarget = Join-Path $staging 'wheels'
    $pinsPath = Join-Path $staging 'constraints.txt'
    $null = [IO.Directory]::CreateDirectory($bundle)
    try {
        git archive --format=zip "--output=$appZip" $commit -- server.py caxa_mcp LICENSE examples/engineering-rules.json
        if ($LASTEXITCODE) { throw 'Cannot archive the committed application.' }
        Expand-Archive -LiteralPath $appZip -DestinationPath $bundle
        $version = '3.14.11'
        $embedSha = '52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964'
        Invoke-WebRequest -Uri "https://www.python.org/ftp/python/$version/python-$version-embed-amd64.zip" -OutFile $embedZip -TimeoutSec 90
        if ((Get-FileHash -LiteralPath $embedZip -Algorithm SHA256).Hash -ne $embedSha) {
            throw 'Python.org embeddable runtime checksum mismatch.'
        }
        Expand-Archive -LiteralPath $embedZip -DestinationPath $runtime
        @('python314.zip', '.', '..', 'import site') | Set-Content -LiteralPath (Join-Path $runtime 'python314._pth') -Encoding ascii
        $embeddedPython = Join-Path $runtime 'python.exe'

        $pins | Set-Content -LiteralPath $pinsPath -Encoding utf8
        $relativePins = Resolve-Path -LiteralPath $pinsPath -Relative
        & $uv --no-config --no-cache pip install --no-sources --no-build --default-index https://pypi.org/simple --link-mode copy `
            --python $embeddedPython --target $wheelTarget --constraint $relativePins --requirement pyproject.toml --extra exb --extra plots
        if ($LASTEXITCODE) { throw 'Failed to stage runtime dependencies.' }
        $sitePackages = Join-Path $runtime 'Lib/site-packages'
        $null = [IO.Directory]::CreateDirectory($sitePackages)
        # Keep importable packages and license metadata, not build-directory launchers.
        Get-ChildItem -LiteralPath $wheelTarget | Where-Object { $_.Name -notin @('bin', 'Scripts', '__pycache__') -and !$_.Name.StartsWith('.') } |
            Copy-Item -Destination $sitePackages -Recurse
        $modules = Join-Path $bundle 'crx'
        $null = [IO.Directory]::CreateDirectory($modules)
        Copy-Item -LiteralPath $crx -Destination $modules
        Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'README.md'), (Join-Path $PSScriptRoot 'run-app.cmd'), (Join-Path $PSScriptRoot 'check-env.cmd') -Destination $bundle
        $metadata = & $embeddedPython -B -c 'import asyncio, json, ezexb, win32pipe, pypdf, pypdfium2, reportlab; from caxa_mcp import __version__; from caxa_mcp.server import mcp; print(json.dumps([__version__,len(asyncio.run(mcp.list_tools()))]))'
        if ($LASTEXITCODE) { throw 'Embedded MCP metadata check failed.' }
        $service, $tools = $metadata | ConvertFrom-Json
        if (!$service -or !$tools) { throw 'Missing embedded service version or tool count.' }
        @("Server commit: $commit", "Service version: $service", "MCP tools: $tools", "CPython win-amd64: $version", "CRX SHA256: $((Get-FileHash -LiteralPath $crx).Hash)") |
            Set-Content -LiteralPath (Join-Path $bundle 'BUILD-INFO.txt') -Encoding ascii

        $temporaryZip = Join-Path $staging 'portable.zip'
        [IO.Compression.ZipFile]::CreateFromDirectory($bundle, $temporaryZip, [IO.Compression.CompressionLevel]::Optimal, $true)
        [IO.File]::Copy($temporaryZip, $output, $false)
    } finally {
        $resolved = (Resolve-Path -LiteralPath $staging).ProviderPath
        if ($resolved -ne $staging -or (Split-Path -Parent $resolved) -ne $build -or
            ((Get-Item -LiteralPath $resolved).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "The packaging directory was not safe to clean: $staging"
        }
        [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory($resolved, 'OnlyErrorDialogs', 'SendToRecycleBin')
    }
} finally {
    Pop-Location
}
Get-Item -LiteralPath $output
