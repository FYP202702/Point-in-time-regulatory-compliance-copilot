# Short-cut for Rami's CLI on Windows:   .\scripts\windows\rami.ps1 check-db
# Same as:  .\.venv\Scripts\python.exe -m copilot_data.cli check-db
# (the CLI reads .env by itself, so nothing needs exporting)
& "$PSScriptRoot\..\..\.venv\Scripts\python.exe" -m copilot_data.cli @args
