# Start the app.
#   .\run.ps1        -> build the React UI once, then serve everything from http://localhost:8000
#   .\run.ps1 -Dev   -> hot-reload: FastAPI on :8000 + Vite dev server on http://localhost:5173
param([switch]$Dev)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
$server = @('-m', 'uvicorn', 'src.langgraphagenticai.api.server:create_app', '--factory', '--port', '8000')

if (-not (Test-Path (Join-Path $root 'frontend\node_modules'))) {
    npm --prefix (Join-Path $root 'frontend') install
}

if ($Dev) {
    $api = Start-Process -FilePath $python -ArgumentList ($server + '--reload') -WorkingDirectory $root -PassThru -NoNewWindow
    try {
        npm --prefix (Join-Path $root 'frontend') run dev
    } finally {
        Stop-Process -Id $api.Id -ErrorAction SilentlyContinue
    }
} else {
    npm --prefix (Join-Path $root 'frontend') run build
    Push-Location $root
    try { & $python @server } finally { Pop-Location }
}
