# Installs visually-teach-me-anything into .\.venv (Windows PowerShell).
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

$py = $null
foreach ($v in @("3.12", "3.11", "3.10")) {
  try { & py "-$v" -c "print(1)" *> $null; if ($LASTEXITCODE -eq 0) { $py = @("py", "-$v"); break } } catch {}
}
if (-not $py) {
  try { & python --version *> $null; $py = @("python") } catch {}
}
if (-not $py) { Write-Error "Python 3.10-3.12 is required: https://www.python.org/downloads/windows/"; exit 1 }
Write-Host "Using $($py -join ' ')"

if (Get-Command uv -ErrorAction SilentlyContinue) {
  if (-not (Test-Path .venv)) { uv venv --python ($py[-1].TrimStart('-')) .venv }
  uv pip install --python .venv\Scripts\python.exe -e ".[all]"
} else {
  if (-not (Test-Path .venv)) { & $py[0] $py[1..9] -m venv .venv }
  .\.venv\Scripts\python.exe -m pip install --upgrade pip
  .\.venv\Scripts\python.exe -m pip install -e ".[all]"
  if ($LASTEXITCODE -ne 0) {
    Write-Host "Full install failed; installing without Manim so Storybook still works."
    .\.venv\Scripts\python.exe -m pip install -e ".[canvas]"
  }
}

Write-Host "Downloading a headless Chromium for the Storybook engine..."
try { .\.venv\Scripts\python.exe -m playwright install chromium } catch { Write-Host "(skipped: Edge or Chrome is used automatically if installed)" }

if (-not (Test-Path .env)) { Copy-Item .env.example .env }

Write-Host @"

Installed. Next:

  .\.venv\Scripts\Activate.ps1
  # use your ChatGPT subscription (default connection):
  npm install -g @openai/codex ; codex login
  vtma doctor
  vtma serve        # opens http://localhost:8765

"@
