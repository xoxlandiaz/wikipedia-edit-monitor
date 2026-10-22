@echo off
REM Runs the assessed collector and restarts it if it stops (crash, network loss, reboot via Task Scheduler).
cd /d "%~dp0.."
:loop
python -m wikimon run --db data\assessed\wikimon.sqlite
echo Collector stopped at %date% %time%, restarting in 30 s...
timeout /t 30 /nobreak >nul
goto loop
