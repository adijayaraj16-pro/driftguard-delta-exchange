# Saves your Delta DEMO API key into .streamlit\secrets.toml (git-ignored) and tests it.
# No pasting needed: it reads the clipboard after you click Delta's copy icons.
# The key and secret are never printed, and the clipboard is cleared afterwards.
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$py = Join-Path $here "..\.venv\Scripts\python.exe"

function Read-FromClipboard($label) {
    while ($true) {
        Write-Host ""
        Write-Host "Click the copy icon next to '$label' on the Delta page, then come back here and press Enter." -ForegroundColor Cyan
        [void](Read-Host)
        $v = (Get-Clipboard -Raw)
        if ($v) { $v = $v.Trim() }
        if ($v -and $v.Length -ge 16 -and $v.Length -le 128 -and $v -notmatch '\s') {
            Write-Host "  got $label ($($v.Length) characters)" -ForegroundColor Green
            return $v
        }
        $why = if (-not $v) { "clipboard is EMPTY (the copy didn't reach Windows)" } elseif ($v -match '\s') { "clipboard has spaces ($($v.Length) chars)" } else { "clipboard has $($v.Length) chars, expected 16-128" }
        Write-Host "  Not accepted: $why." -ForegroundColor Red
        Write-Host "  Tip: double-click the value on the Delta page to select it, press Ctrl+C, then Enter here." -ForegroundColor Red
    }
}

Write-Host "DriftGuard - save Delta Demo API key" -ForegroundColor DarkYellow
$key = Read-FromClipboard "API Key"
$sec = Read-FromClipboard "API Secret"
if ($key -eq $sec) { Write-Host "Key and secret are identical - copy the API Secret, not the key twice." -ForegroundColor Red; Read-Host "Press Enter to close"; exit 1 }
Set-Clipboard -Value " "

$dir = Join-Path $here ".streamlit"
New-Item -ItemType Directory -Force $dir | Out-Null
$file = Join-Path $dir "secrets.toml"
"DELTA_API_KEY = `"$key`"`nDELTA_API_SECRET = `"$sec`"`n" | Set-Content -Encoding utf8 -NoNewline $file
Write-Host "`nSaved to .streamlit\secrets.toml (git-ignored). Clipboard cleared. Testing against Delta Demo..."

$env:DG_KEY = $key; $env:DG_SEC = $sec
& $py -c @"
import os, sys
sys.path.insert(0, r'$here')
from dg.delta_client import DeltaClient, DeltaError
c = DeltaClient(api_key=os.environ['DG_KEY'], api_secret=os.environ['DG_SEC'])
try:
    p = c.positions(); f = c.fills(max_pages=1)
    print(f'WORKS: {len(p)} open position(s), {len(f)} recent fill(s) read from Delta Demo.')
except DeltaError as e:
    print('DOES NOT WORK:', e.kind, '-', e.args[0])
    if e.kind == 'unauthorized': print('A new key needs ~5 minutes to activate. Also check: made on DEMO, IP whitelist = this network, laptop clock correct.')
"@
Remove-Item Env:DG_KEY, Env:DG_SEC
Read-Host "`nPress Enter to close"
