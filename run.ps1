# Start the app.
#   .\run.ps1        -> build the React UI once, then serve everything from http://localhost:8000
#   .\run.ps1 -Dev   -> hot-reload: FastAPI on :8000 + Vite dev server on http://localhost:5173
#   .\run.ps1 -Backup -> copy your chats and document indexes to backups\<date-time>\ (keeps the last 10)
#   .\run.ps1 -ResetPassword -> set a new password for an account whose password was forgotten
#
# The server listens on 127.0.0.1 only, so other computers can't reach it. Don't add
# "--host 0.0.0.0": anyone on your network could then read your chats and use your API keys.
param([switch]$Dev, [switch]$Backup, [switch]$ResetPassword)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
if ($Backup) {
    Push-Location $root
    try { & $python -m src.langgraphagenticai.backup } finally { Pop-Location }
    exit $LASTEXITCODE
}
if ($ResetPassword) {
    Push-Location $root
    try { & $python -m src.langgraphagenticai.reset_password } finally { Pop-Location }
    exit $LASTEXITCODE
}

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
