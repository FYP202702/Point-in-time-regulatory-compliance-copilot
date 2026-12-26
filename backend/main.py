"""Compliance Copilot API (Tony's lane).
Run from the repo root with: python -m uvicorn backend.main:app --reload
"""
from __future__ import annotations

import os
from datetime import date
from functools import lru_cache

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from copilot_data.config import DataSettings
from copilot_data.db import connect
from copilot_data.diff import diff_section
from copilot_data.alerts import add_watch, list_alerts, list_watches, mark_seen, remove_watch
from copilot_data.delivery import (
    deliver_pending_alerts,
    delivery_status,
    queue_alert_deliveries,
    retry_delivery,
)
from copilot_data.snapshot_manager import SnapshotManager
from copilot_data.store import Store, now_iso
from copilot_shared.contract import is_in_force
from copilot_shared.envfile import load_dotenv

from .engine import DEFAULT_DISCLAIMER, build_engine
from .auth import AuthSettings, authenticate, ensure_schema, get_user, password_hash, require_role, verify_token

load_dotenv()   # same .env the CLI reads; real environment variables still win

app = FastAPI(title="Compliance Copilot API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.environ.get("COPILOT_CORS_ORIGINS", "http://localhost:3000").split(","),
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "Authorization"],
)


# ---------------------------------------------------------------- wiring
@lru_cache
def settings() -> DataSettings:
    return DataSettings()


@lru_cache
def store() -> Store:
    s = Store(connect(settings().db_url))
    s.init_schema()
    ensure_schema(s, AuthSettings.from_env())
    return s


@lru_cache
def engine():
    return build_engine(store(), settings().parts)


def snapshot_manager() -> SnapshotManager:
    return SnapshotManager(store(), settings=DataSettings())


def _coverage() -> tuple[date, date]:
    """The range the ENGINE can answer for (Brian's index, or the stub's database)."""
    lo, hi = engine().coverage()
    if lo is None:
        raise HTTPException(503, "No data loaded yet: the answer engine has an empty index.")
    return lo, hi


def _check_date(d: date) -> None:
    lo, _ = _coverage()
    if d < lo:
        raise HTTPException(422, f"as-of date {d} is before our coverage starts ({lo}).")
    if d > date.today():
        raise HTTPException(422, f"as-of date {d} is in the future.")


def _check_store_date(d: date) -> None:
    """Sections, history and diff come from Rami's database, whose range can differ from the index."""
    lo, hi = store().coverage()
    if lo is None:
        raise HTTPException(503, "No active snapshots in the database yet. Ingest data first (rami.ps1).")
    if d < lo:
        raise HTTPException(422, f"date {d} is before the database coverage starts ({lo}).")
    if d > date.today():
        raise HTTPException(422, f"date {d} is in the future.")


def _check_admin_part(part: str) -> None:
    if part not in settings().parts:
        raise HTTPException(422, f"Part {part} is not enabled. Configured parts: {', '.join(settings().parts)}")


def _check_admin_range(start: date, end: date) -> None:
    if start > end:
        raise HTTPException(422, "start must not be after end")
    if end > date.today():
        raise HTTPException(422, "end must not be in the future")


def _admin_snapshot_part(snapshot_id: str) -> str:
    row = store().db.one("SELECT part FROM snapshots WHERE snapshot_id = ?", (snapshot_id,))
    if not row:
        raise HTTPException(404, f"Unknown snapshot: {snapshot_id}")
    _check_admin_part(row["part"])
    return row["part"]


# ---------------------------------------------------------------- models
class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    as_of: date | None = None          # default: end of coverage


class Citation(BaseModel):
    label: str | None = None
    version_id: str
    section_id: str
    heading: str
    path: list[str]
    valid_from: date
    valid_to: date | None
    quote: str | None = None


class SubAnswer(BaseModel):
    question: str
    status: str                         # "answered" | "abstained"
    answer: str
    as_of: date
    snapshot_date: date
    section_path: str | None
    abstain_reason: str | None = None
    warnings: list[str] = []
    citations: list[Citation]


class AskResponse(BaseModel):
    query_id: str | None = None
    engine: str
    status: str                         # "answered" | "partial" | "abstained" | "error"
    summary: str
    disclaimer: str
    sub_answers: list[SubAnswer]


class PartRequest(BaseModel):
    part: str = Field(pattern=r"^\d{4}$")


class PlanRequest(BaseModel):
    part: str = Field(pattern=r"^\d{4}$")
    start: date
    end: date
    max_dates: int = Field(default=12, ge=2, le=50)


class FetchRequest(BaseModel):
    part: str = Field(pattern=r"^\d{4}$")
    dates: list[date] = Field(min_length=1, max_length=50)


class SnapshotActionRequest(BaseModel):
    snapshot_id: str = Field(min_length=3, max_length=100)
    reason: str | None = Field(default=None, max_length=500)


class WatchRequest(BaseModel):
    section_id: str = Field(min_length=3, max_length=30)
    label: str | None = Field(default=None, max_length=200)
    created_by: str | None = Field(default=None, max_length=100)
    email_recipients: list[str] = Field(default_factory=list, max_length=20)


class WatchRemoveRequest(BaseModel):
    watch_id: str = Field(min_length=3, max_length=100)


class AlertSeenRequest(BaseModel):
    alert_id: str = Field(min_length=3, max_length=100)


class AlertDeliveryRequest(BaseModel):
    alert_id: str | None = Field(default=None, min_length=3, max_length=100)


class DeliveryRetryRequest(BaseModel):
    delivery_id: str = Field(min_length=3, max_length=100)


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=500)


class UserRequest(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str | None = Field(default=None, min_length=8, max_length=500)
    role: str
    active: bool = True


# ---------------------------------------------------------------- endpoints
@app.get("/api/v1/health")
def health():
    return {"status": "ok", "db": store().db.ping(), "engine": engine().name}


@app.get("/api/v1/coverage", dependencies=[require_role("viewer")])
def coverage():
    lo, hi = _coverage()
    d_lo, d_hi = store().coverage()
    return {"start": lo, "end": hi, "parts": engine().parts(), "diff_start": d_lo, "diff_end": d_hi}


@app.post("/api/v1/ask", response_model=AskResponse, dependencies=[require_role("viewer")])
def ask(req: AskRequest):
    _, hi = _coverage()
    on = req.as_of or hi
    _check_date(on)
    payload = engine().ask(req.question, on)
    subs: list[SubAnswer] = []
    for raw in payload["sub_answers"]:
        snap = raw["snapshot_date"]
        status, answer, reason, cites = raw["status"], raw["answer"], raw["abstain_reason"], raw["citations"]
        # defence in depth: a citation that was not in force on the answer's date must never reach the user
        if any(not is_in_force(c["valid_from"], c["valid_to"], snap) for c in cites):
            status, reason, cites = "abstained", "GUARD_BLOCKED", []
            answer = "Withheld: a cited provision was not in force on this date."
        subs.append(SubAnswer(
            question=raw["question"], status=status, answer=answer, as_of=raw["as_of"], snapshot_date=snap,
            section_path=" > ".join(cites[0]["path"]) if cites else None, abstain_reason=reason,
            warnings=raw["warnings"], citations=[Citation(**c) for c in cites]))
    n_ok = sum(s.status == "answered" for s in subs)
    overall = payload["status"]
    if overall != "error" and subs:
        overall = "answered" if n_ok == len(subs) else ("partial" if n_ok else "abstained")
    return AskResponse(query_id=payload["query_id"], engine=engine().name, status=overall,
                       summary=payload["summary"], disclaimer=payload["disclaimer"] or DEFAULT_DISCLAIMER,
                       sub_answers=subs)


@app.get("/api/v1/sections", dependencies=[require_role("viewer")])
def list_sections(part: str, as_of: date | None = None):
    _, hi = store().coverage()
    on = as_of or hi
    _check_store_date(on)
    return [{"section_id": v.section_id, "heading": v.heading, "path": v.path, "version_id": v.version_id}
            for v in store().versions_at(part, on)]


@app.get("/api/v1/sections/{section_id}", dependencies=[require_role("viewer")])
def get_section(section_id: str, as_of: date | None = None):
    _, hi = store().coverage()
    on = as_of or hi
    _check_store_date(on)
    v = store().version_at(section_id, on)
    if v is None:
        raise HTTPException(404, f"{section_id} was not in force on {on}.")
    return {**v.to_dict(), "amendments": store().amendments_for_version(v.version_id)}


@app.get("/api/v1/sections/{section_id}/history", dependencies=[require_role("viewer")])
def section_history(section_id: str):
    hist = store().section_history(section_id)
    if not hist:
        raise HTTPException(404, f"Unknown section {section_id}.")
    return [{**v.to_dict(), "amendments": store().amendments_for_version(v.version_id)} for v in hist]


@app.get("/api/v1/diff", dependencies=[require_role("viewer")])
def diff(section_id: str, date_a: date, date_b: date):
    _check_store_date(date_a)
    _check_store_date(date_b)
    return diff_section(store(), section_id, date_a, date_b).to_dict()


# ---------------------------------------------------------------- authentication
@app.get("/api/v1/auth/status")
def auth_status():
    auth = AuthSettings.from_env()
    return {"enabled": auth.enabled, "roles": ["viewer", "analyst", "admin"]}


@app.post("/api/v1/auth/login")
def auth_login(req: LoginRequest):
    auth = AuthSettings.from_env()
    if not auth.enabled:
        raise HTTPException(404, "Authentication is disabled")
    if not auth.secret:
        raise HTTPException(503, "COPILOT_AUTH_SECRET is not configured")
    token = authenticate(store(), auth, req.username, req.password)
    payload = verify_token(auth, token)
    return {"access_token": token, "token_type": "bearer", "username": payload["sub"], "role": payload["role"]}


@app.get("/api/v1/auth/me")
def auth_me(request: Request):
    auth = AuthSettings.from_env()
    if not auth.enabled:
        return {"username": "anonymous", "role": "admin", "authenticated": False}
    authorization = request.headers.get("Authorization", "")
    if not authorization.startswith("Bearer "):
        raise HTTPException(401, "Authentication required")
    payload = verify_token(auth, authorization[7:].strip())
    ensure_schema(store(), auth)
    user = get_user(store(), payload["sub"])
    if not user or not user["active"]:
        raise HTTPException(401, "Account is unavailable")
    return {**user, "authenticated": True}


@app.get("/api/v1/admin/users", dependencies=[require_role("admin")])
def admin_users():
    return {
        "users": store().db.query(
            "SELECT username, role, active, created_at, updated_at FROM users ORDER BY username"
        )
    }


@app.post("/api/v1/admin/users", dependencies=[require_role("admin")])
def admin_upsert_user(req: UserRequest):
    if req.role not in {"viewer", "analyst", "admin"}:
        raise HTTPException(422, "role must be viewer, analyst, or admin")
    username = req.username.strip().lower()
    if not username:
        raise HTTPException(422, "username is required")
    existing = store().db.one("SELECT username FROM users WHERE username = ?", (username,))
    now = now_iso()
    if existing:
        if req.password:
            store().db.execute(
                "UPDATE users SET password_hash=?, role=?, active=?, updated_at=? WHERE username=?",
                (password_hash(req.password), req.role, int(req.active), now, username),
            )
        else:
            store().db.execute(
                "UPDATE users SET role=?, active=?, updated_at=? WHERE username=?",
                (req.role, int(req.active), now, username),
            )
    else:
        if not req.password:
            raise HTTPException(422, "password is required for a new user")
        store().db.execute(
            "INSERT INTO users(username, password_hash, role, active, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?)",
            (username, password_hash(req.password), req.role, int(req.active), now, now),
        )
    return {"username": username, "role": req.role, "active": req.active}


# ---------------------------------------------------------------- admin endpoints
@app.get("/api/v1/admin/overview", dependencies=[require_role("analyst")])
def admin_overview():
    lo, hi = store().coverage()
    mgr = snapshot_manager()
    return {
        "parts": list(settings().parts),
        "coverage": {"start": lo.isoformat() if lo else None, "end": hi.isoformat() if hi else None},
        "counts": store().counts(),
        "storage": mgr.storage_report(),
        "runs": store().runs(20),
    }


@app.get("/api/v1/admin/snapshots", dependencies=[require_role("analyst")])
def admin_snapshots(part: str | None = None, active_only: bool = False):
    if part is not None:
        _check_admin_part(part)
    return {"snapshots": store().list_snapshots(part, active_only)}


@app.get("/api/v1/admin/sections", dependencies=[require_role("analyst")])
def admin_sections(part: str):
    _check_admin_part(part)
    return {"section_ids": store().section_ids(part)}


@app.post("/api/v1/admin/snapshots/amendment-dates", dependencies=[require_role("admin")])
def admin_refresh_amendment_dates(req: PartRequest):
    _check_admin_part(req.part)
    try:
        n = snapshot_manager().refresh_amendment_dates(req.part)
        return {"rows": n, "distinct_dates": len(store().distinct_amendment_dates(req.part))}
    except Exception as exc:
        raise HTTPException(502, f"Could not refresh amendment dates: {type(exc).__name__}: {exc}") from exc


@app.post("/api/v1/admin/snapshots/federal-register", dependencies=[require_role("admin")])
def admin_fetch_federal_register(req: PartRequest):
    _check_admin_part(req.part)
    try:
        n = snapshot_manager().fetch_federal_register(req.part)
        return {"documents": n}
    except Exception as exc:
        raise HTTPException(502, f"Could not fetch Federal Register documents: {type(exc).__name__}: {exc}") from exc


@app.post("/api/v1/admin/snapshots/plan", dependencies=[require_role("analyst")])
def admin_plan_snapshots(req: PlanRequest):
    _check_admin_part(req.part)
    _check_admin_range(req.start, req.end)
    mgr = snapshot_manager()
    return {
        "dates": [
            d.isoformat()
            for d in mgr.plan_dates(req.part, req.start, req.end, req.max_dates)
        ]
    }


@app.post("/api/v1/admin/snapshots/fetch", dependencies=[require_role("admin")])
def admin_fetch_snapshots(req: FetchRequest):
    _check_admin_part(req.part)
    if any(d > date.today() for d in req.dates):
        raise HTTPException(422, "snapshot dates must not be in the future")
    mgr = snapshot_manager()
    results = []
    for snapshot_date in sorted(set(req.dates)):
        try:
            results.append(mgr.fetch_snapshot(req.part, snapshot_date))
        except Exception as exc:
            raise HTTPException(502, f"Could not fetch {snapshot_date}: {type(exc).__name__}: {exc}") from exc
    return {"snapshots": results}


@app.post("/api/v1/admin/snapshots/fetch-planned", dependencies=[require_role("admin")])
def admin_fetch_planned(req: PlanRequest):
    _check_admin_part(req.part)
    _check_admin_range(req.start, req.end)
    try:
        return {
            "snapshots": snapshot_manager().fetch_planned(
                req.part, req.start, req.end, req.max_dates
            )
        }
    except Exception as exc:
        raise HTTPException(502, f"Could not fetch planned snapshots: {type(exc).__name__}: {exc}") from exc


@app.post("/api/v1/admin/snapshots/rebuild", dependencies=[require_role("admin")])
def admin_rebuild(req: PartRequest):
    _check_admin_part(req.part)
    try:
        result = snapshot_manager().rebuild(req.part)
        return {
            "versions": result.n_versions,
            "added": len(result.changes.added),
            "removed": len(result.changes.removed),
            "changed": len(result.changes.changed),
            "links": result.link_stats,
            "alerts": len(result.alerts_created),
            "delivery": result.delivery,
            "warnings": result.warnings,
        }
    except Exception as exc:
        raise HTTPException(502, f"Could not rebuild {req.part}: {type(exc).__name__}: {exc}") from exc


@app.post("/api/v1/admin/snapshots/retire", dependencies=[require_role("admin")])
def admin_retire_snapshot(req: SnapshotActionRequest):
    if not req.reason or not req.reason.strip():
        raise HTTPException(422, "reason is required")
    _admin_snapshot_part(req.snapshot_id)
    try:
        result = snapshot_manager().retire_snapshot(req.snapshot_id, req.reason.strip())
        return {
            "versions": result.n_versions,
            "added": len(result.changes.added),
            "removed": len(result.changes.removed),
            "warnings": result.warnings,
        }
    except KeyError as exc:
        raise HTTPException(404, f"Unknown snapshot: {req.snapshot_id}") from exc
    except Exception as exc:
        raise HTTPException(502, f"Could not retire snapshot: {type(exc).__name__}: {exc}") from exc


@app.post("/api/v1/admin/snapshots/restore", dependencies=[require_role("admin")])
def admin_restore_snapshot(req: SnapshotActionRequest):
    _admin_snapshot_part(req.snapshot_id)
    try:
        result = snapshot_manager().restore_snapshot(req.snapshot_id)
        return {
            "versions": result.n_versions,
            "added": len(result.changes.added),
            "warnings": result.warnings,
        }
    except KeyError as exc:
        raise HTTPException(404, f"Unknown snapshot: {req.snapshot_id}") from exc
    except Exception as exc:
        raise HTTPException(502, f"Could not restore snapshot: {type(exc).__name__}: {exc}") from exc


@app.get("/api/v1/admin/watches", dependencies=[require_role("analyst")])
def admin_watches():
    return {"watches": list_watches(store())}


@app.post("/api/v1/admin/watches", dependencies=[require_role("admin")])
def admin_add_watch(req: WatchRequest):
    targets = [{"channel": "email", "destination": email} for email in req.email_recipients]
    watch_id = add_watch(store(), req.section_id, req.label, req.created_by, targets)
    return {"watch_id": watch_id}


@app.post("/api/v1/admin/watches/remove", dependencies=[require_role("admin")])
def admin_remove_watch(req: WatchRemoveRequest):
    return {"removed": remove_watch(store(), req.watch_id)}


@app.get("/api/v1/admin/alerts", dependencies=[require_role("analyst")])
def admin_alerts(unseen: bool = False):
    return {"alerts": list_alerts(store(), unseen)}


@app.post("/api/v1/admin/alerts/seen", dependencies=[require_role("analyst")])
def admin_mark_alert_seen(req: AlertSeenRequest):
    return {"updated": mark_seen(store(), req.alert_id)}


@app.get("/api/v1/admin/alerts/delivery-status", dependencies=[require_role("analyst")])
def admin_alert_delivery_status():
    return delivery_status(store())


@app.post("/api/v1/admin/alerts/deliver", dependencies=[require_role("admin")])
def admin_deliver_alerts(req: AlertDeliveryRequest):
    s = settings()
    if req.alert_id:
        queued = queue_alert_deliveries(store(), [req.alert_id], s)
    else:
        queued = 0
    return {"queued": queued, "delivery": deliver_pending_alerts(store(), s), "status": delivery_status(store())}


@app.post("/api/v1/admin/alerts/delivery-retry", dependencies=[require_role("admin")])
def admin_retry_alert_delivery(req: DeliveryRetryRequest):
    retried = retry_delivery(store(), req.delivery_id)
    if not retried:
        raise HTTPException(404, f"Unknown delivery: {req.delivery_id}")
    result = deliver_pending_alerts(store(), settings())
    return {"retried": True, "delivery": result, "status": delivery_status(store())}