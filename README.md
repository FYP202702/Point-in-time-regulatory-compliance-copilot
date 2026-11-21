# Rami — Data & Temporal lane (copilot_data)

Point-in-Time Regulatory Compliance Copilot · ESIB Project P2

```
copilot_data/      eCFR + Federal Register clients, XML parser, versioning (valid_from/valid_to),
                   database (SQLite or PostgreSQL), amendment linking, diff engine,
                   snapshot manager, alerts, export, CLI
copilot_shared/    SHARED CONTRACT (identical copy in Brian's package — see below)
scripts/           golden_helper.py (shared task, runs with your package alone),
                   create_db.sql (PostgreSQL without Docker), create_test_db.sql, sync_index.py (SHARED, needs Brian's package too),
                   windows/ (setup.ps1, rami.ps1, postgres.ps1 — PowerShell helpers)
tests/             your offline tests (XML generated from the fictitious Part 9001)
                   test_integration_rami_brian.py is SHARED: skipped until Brian's package is merged in
docker-compose.db.yml   local PostgreSQL
```

## Run — Windows PowerShell (primary)

Open PowerShell **inside the project folder** (the one that contains `requirements.txt`; check with `dir`).

```powershell
# one-time: venv + install + .env + tests (expect: 42 passed, 2 skipped)
powershell -ExecutionPolicy Bypass -File .\scripts\windows\setup.ps1

# or by hand
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest -q
copy .env.example .env
```

PostgreSQL (Docker Desktop), then the CLI. **Nothing needs exporting**: the CLI reads `.env` itself.

```powershell
.\scripts\windows\postgres.ps1 up          # starts PostgreSQL, creates copilot + copilot_test
.\scripts\windows\rami.ps1 init-db
.\scripts\windows\rami.ps1 check-db
```

`rami.ps1 <command>` is a short-cut for `.\.venv\Scripts\python.exe -m copilot_data.cli <command>`.
No Docker? Install PostgreSQL from postgresql.org, then `psql -U postgres -f scripts\create_db.sql`
and put your URL in `.env`.

The same tests on PostgreSQL (drops and recreates tables in `copilot_test`):

```powershell
$env:COPILOT_TEST_DB_URL="postgresql://copilot:copilot@localhost:5432/copilot_test"
.\.venv\Scripts\python.exe -m pytest -q
Remove-Item Env:COPILOT_TEST_DB_URL
```

Rules that trip people up on Windows: use `copy` not `cp`; activate with `.\.venv\Scripts\Activate.ps1`
(or skip activation and call `.\.venv\Scripts\python.exe` directly); if PowerShell blocks scripts run
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once. If `pip install` fails on `psycopg`,
install Python 3.13 (3.14 may lack a prebuilt driver) and delete `.venv`.

<details><summary>macOS / Linux equivalent</summary>

```bash
pip install -r requirements.txt && pytest -q
docker compose -f docker-compose.db.yml up -d
cp .env.example .env
python -m copilot_data.cli init-db && python -m copilot_data.cli check-db
COPILOT_TEST_DB_URL=postgresql://copilot:copilot@localhost:5432/copilot_test pytest -q
```
</details>

The step-by-step guide (database connection first) is "Rami's Lane: Data & Temporal Layer".

## Shared files — keep identical in both packages

`copilot_shared/` (incl. `envfile.py`), `scripts/sync_index.py`, `tests/test_integration_rami_brian.py`.
Change them only with Brian agreeing, and copy the change to his package (or merge both
packages into one Git repository).

## Handing data to Brian

```powershell
.\scripts\windows\rami.ps1 export      # data\section_versions.jsonl + data\section_versions.meta.json
```
