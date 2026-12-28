@echo off
rem Saves your Gemini key in the file .env in this folder. The key is not shown while you type, and .env never goes to GitHub.
cd /d "%~dp0"
echo With a free key Google may read what is sent to it.
echo.
start "" "https://aistudio.google.com/apikey"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$s = Read-Host 'Paste your Gemini key and press Enter' -AsSecureString; $k = (New-Object Net.NetworkCredential('', $s)).Password.Trim(); if ($k -cnotmatch '^(AIza[A-Za-z0-9_-]{30,60}|AQ\.[A-Za-z0-9_.-]{30,300})$') { Write-Host 'That does not look like a Gemini key: they start with AIza or AQ. and have no spaces. Nothing was saved.'; exit 1 }; $f = Join-Path (Get-Location) '.env'; $l = @(); if (Test-Path $f) { $l = @(Get-Content $f -Encoding UTF8 | Where-Object { $_ -notmatch '^\s*GEMINI_API_KEY\s*=' }) }; [IO.File]::WriteAllLines($f, [string[]]($l + ('GEMINI_API_KEY' + '=' + $k))); icacls $f /inheritance:r /grant:r ($env:USERNAME + ':F') 'SYSTEM:F' | Out-Null; Write-Host 'Saved. Restart the dashboard to use it.'"
pause
