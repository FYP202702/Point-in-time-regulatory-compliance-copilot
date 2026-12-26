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

## Change alert delivery

Watched sections can receive change alerts through Slack or email. Configure the optional
variables in `.env`:

```text
ALERT_SLACK_WEBHOOK_URL=https://hooks.slack.com/services/...
ALERT_EMAIL_RECIPIENTS=ops@example.com,compliance@example.com
ALERT_SMTP_HOST=smtp.example.com
ALERT_SMTP_PORT=587
ALERT_SMTP_USERNAME=...
ALERT_SMTP_PASSWORD=...
ALERT_SMTP_FROM=alerts@example.com
ALERT_SMTP_USE_TLS=true
ALERT_MAX_ATTEMPTS=3
```

Email recipients can also be attached to an individual watch from the Administration UI.
Rebuilding a part queues new alert deliveries automatically. Delivery jobs are recorded in
PostgreSQL/SQLite, retried up to `ALERT_MAX_ATTEMPTS`, and visible with sent/failed status.

CLI:

```powershell
.\.venv\Scripts\python.exe -m copilot_data.cli watch-add 1026.18 --email ops@example.com
.\.venv\Scripts\python.exe -m copilot_data.cli alert-deliver
.\.venv\Scripts\python.exe -m copilot_data.cli alert-delivery-status
```

## Shared files — keep identical in both packages

`copilot_shared/` (incl. `envfile.py`), `scripts/sync_index.py`, `tests/test_integration_rami_brian.py`.
Change them only with Brian agreeing, and copy the change to his package (or merge both
packages into one Git repository).

## Handing data to Brian

```powershell
.\scripts\windows\rami.ps1 export      # data\section_versions.jsonl + data\section_versions.meta.json
```
# Tony
## Run the app (API + UI)

Setup, PostgreSQL and the `rami.ps1` CLI are described above. This section covers the application layer (API and UI).

**What you need that is not in Git**

- `data\index.sqlite`: Brian's search index. Get it from the team and put it in `data\`.
- A Gemini API key in your local `.env` as `LLM_API_KEY`. Never commit it.
- Node.js 18+ for the UI (or use Docker for the UI, see below).

**1. Configure `.env`**

Copy `.env.example` to `.env` (see above), then set `LLM_API_KEY`. The other engine settings are already in `.env.example`.

**2. Load data into the database** (used by the "What changed?" panel; answers come from the index)

```powershell
.\scripts\windows\postgres.ps1 up
.\scripts\windows\rami.ps1 init-db
for $part in 1002,1005,1024,1026 {
  .\scripts\windows\rami.ps1 amendment-dates --part $part
  .\scripts\windows\rami.ps1 fr-fetch --part $part
  .\scripts\windows\rami.ps1 fetch-planned --part $part --start 2022-01-01 --end 2026-09-01 --max 6
  .\scripts\windows\rami.ps1 rebuild --part $part
}
```

Brian's index covers parts 1002, 1005, 1024 and 1026 from 2021-01-01. Ask Rami which parts and dates he loaded so your database matches it.

**3. Start the API**

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload
```

Open http://localhost:8000/api/v1/health. It should show `"engine":"pipeline"`. API docs: http://localhost:8000/docs. After editing `.env`, restart the API (`--reload` does not watch `.env`).

**4. Start the UI**

```powershell
cd frontend
npm install
npm start
```

Open http://localhost:3000. Without Node: `docker compose up --build frontend`.

The **Administration** tab provides snapshot planning and lifecycle controls: review and
select amendment dates, add explicit dates, fetch selected snapshots, rebuild versions,
retire/restore snapshots, inspect snapshot metadata, and review recent ingest operations.
The controls are limited to parts configured in `COPILOT_PARTS`; only admins can mutate
snapshot data.

**Everything in Docker:** stop the standalone database first (`.\scripts\windows\postgres.ps1 down`), then `docker compose up --build`. The backend reads your `.env` and mounts `.\data`.

**Tests:** `.\.venv\Scripts\python.exe -m pytest -q`

Frontend tests run with:

```bash
cd frontend
npm install
npm run test:ci
npm run build
```

**Troubleshooting**

| Symptom | Cause |
|---|---|
| `/health` shows `"engine":"stub"` | Index file or key missing. The API terminal prints why (`Using the stub engine instead of copilot_ai: ...`). |
| Answer shows `LLM_ERROR` / HTTP 429 | Gemini quota used up. Wait, set `LLM_MODEL=gemini-3.1-flash-lite`, or use another key. Restart the API after editing `.env`. |
| "What changed?" shows a coverage error | The section is outside the local database range. |
| `running scripts is disabled` | Run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` in that terminal. |

## Authentication and roles

Authentication is optional for local demonstrations. Enable it in `.env`:

```text
COPILOT_AUTH_ENABLED=true
COPILOT_AUTH_SECRET=replace-with-a-long-random-secret
COPILOT_AUTH_TOKEN_TTL=28800
COPILOT_AUTH_BOOTSTRAP_USERNAME=admin
COPILOT_AUTH_BOOTSTRAP_PASSWORD=replace-with-a-strong-password
```

Restart the API after changing these values. The bootstrap account is created once in the
database if it does not already exist.

Roles:

- `viewer`: read-only question, section, history, and diff access.
- `analyst`: operational read access and alert marking.
- `admin`: snapshot and delivery operations, watch changes, and user management.