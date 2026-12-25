@echo off
REM Opens the staff pages that run on the server, through SSH.
REM Needs a "stockgood-hk" entry in %USERPROFILE%\.ssh\config. Keep the ssh window open while working.
start "Stockgood server" /min ssh -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -L 127.0.0.1:5175:127.0.0.1:8002 stockgood-hk
timeout /t 4 /nobreak >nul
start "" http://localhost:5175
