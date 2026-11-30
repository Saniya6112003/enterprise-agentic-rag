# Starts the FastAPI backend and the Streamlit chat UI in two separate windows.
# Usage (from the project folder):  powershell -ExecutionPolicy Bypass -File .\start_demo.ps1
# Add -Evals to also open the evaluation dashboard.
param([switch]$Evals)

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$venv = Join-Path $root ".venv\Scripts"

if (-not (Test-Path (Join-Path $venv "python.exe"))) {
    Write-Error "No .venv found. Create it with: py -3.13 -m venv .venv; .\.venv\Scripts\pip install -r requirements-lock.txt"
    exit 1
}

$env:PYTHONIOENCODING = "utf-8"

Start-Process powershell -WorkingDirectory $root -ArgumentList '-NoExit', '-Command',
    "`$Host.UI.RawUI.WindowTitle='RAG Backend :8000'; & '$venv\uvicorn.exe' app.main:app --port 8000"

# Give the backend a head start (guardrails + model loading) before the UI connects.
Write-Host "Waiting for backend on http://localhost:8000 ..."
$deadline = (Get-Date).AddSeconds(120)
do {
    Start-Sleep -Seconds 3
    try { $ok = (Invoke-WebRequest -UseBasicParsing http://localhost:8000/ -TimeoutSec 3).StatusCode -eq 200 } catch { $ok = $false }
} until ($ok -or (Get-Date) -gt $deadline)

if ($ok) { Write-Host "Backend is up." } else { Write-Warning "Backend not responding yet - check the 'RAG Backend' window." }

# The showcase website (live demo, architecture, evals, guardrails, gateway) is served by the backend itself.
Write-Host "Showcase website: http://localhost:8000/showcase"
Start-Process "http://localhost:8000/showcase"

Start-Process powershell -WorkingDirectory $root -ArgumentList '-NoExit', '-Command',
    "`$Host.UI.RawUI.WindowTitle='Chat UI'; & '$venv\streamlit.exe' run ui/app.py --server.port 8501"

if ($Evals) {
    Start-Process powershell -WorkingDirectory $root -ArgumentList '-NoExit', '-Command',
        "`$Host.UI.RawUI.WindowTitle='Eval Dashboard'; & '$venv\streamlit.exe' run evals/app.py --server.port 8502"
}
