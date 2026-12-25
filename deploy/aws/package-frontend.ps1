param(
    [Parameter(Mandatory = $true)]
    [string]$ApiUrl,
    [string]$OutputDirectory = (Join-Path $PSScriptRoot 'out')
)

$ErrorActionPreference = 'Stop'
$ApiUri = [Uri]$ApiUrl
if (-not $ApiUri.IsAbsoluteUri -or $ApiUri.Scheme -ne 'https' -or $ApiUri.AbsolutePath -ne '/') {
    throw 'ApiUrl must be an HTTPS origin without an API path.'
}

$Root = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$Frontend = Join-Path $Root 'frontend'
$Output = [IO.Path]::GetFullPath($OutputDirectory)
$BuildDirectory = Join-Path $Output ([Guid]::NewGuid().ToString('N'))
$Archive = Join-Path $Output 'amplify.zip'
New-Item -ItemType Directory -Path $BuildDirectory -Force | Out-Null

$PreviousApiUrl = $env:VITE_API_URL
try {
    $env:VITE_API_URL = $ApiUrl.TrimEnd('/')
    Push-Location $Frontend
    try {
        npm run build -- --outDir $BuildDirectory
        if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed.' }
    } finally {
        Pop-Location
    }
    Compress-Archive -Path (Join-Path $BuildDirectory '*') -DestinationPath $Archive -Force
    Write-Output "Amplify upload archive: $Archive"
} finally {
    if ($null -eq $PreviousApiUrl) {
        Remove-Item Env:VITE_API_URL -ErrorAction SilentlyContinue
    } else {
        $env:VITE_API_URL = $PreviousApiUrl
    }
}
