# Local PostgreSQL on Windows through Docker Desktop (https://www.docker.com/products/docker-desktop/).
#   .\scripts\windows\postgres.ps1 up      start (first run downloads the image, creates copilot + copilot_test)
#   .\scripts\windows\postgres.ps1 down    stop (data is kept)
#   .\scripts\windows\postgres.ps1 psql    open a psql shell inside the container
param([Parameter(Position=0)][ValidateSet("up","down","psql")][string]$Action = "up")
Set-Location "$PSScriptRoot\..\.."
switch ($Action) {
  "up"   { docker compose -f docker-compose.db.yml up -d; docker compose -f docker-compose.db.yml ps }
  "down" { docker compose -f docker-compose.db.yml down }
  "psql" { docker compose -f docker-compose.db.yml exec db psql -U copilot -d copilot }
}
