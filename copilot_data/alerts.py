"""
Change alerting on watched sections.

An admin "watches" a section (e.g. 1026.18). Every time the versions of a part
are rebuilt (after a new snapshot is fetched or one is retired), the snapshot
manager passes the list of NEW version ids here; each one belonging to a
watched section raises an alert with a short summary of what changed and the
Federal Register rule(s) behind it.

Alerts are stored in the database. Tony's admin screen lists them, marks
them seen, and shows delivery status. Delivery jobs are sent by email or
Slack and retried through the delivery module.
"""
from __future__ import annotations

import json
import uuid
from datetime import timedelta
from typing import Any

from .diff import diff_section
from .store import Store, now_iso


def add_watch(store: Store, section_id: str, label: str | None = None, created_by: str | None = None,
              delivery_targets: list[dict[str, str]] | None = None) -> str:
    existing = store.db.one("SELECT watch_id FROM watches WHERE section_id = ? AND active = 1", (section_id,))
    if existing:
        watch_id = existing["watch_id"]
    else:
        watch_id = uuid.uuid4().hex[:12]
        store.db.execute("INSERT INTO watches(watch_id, section_id, label, created_by, created_at, active) VALUES (?,?,?,?,?,1)",
                         (watch_id, section_id, label, created_by, now_iso()))
    for target in delivery_targets or []:
        channel = str(target.get("channel", "")).strip().lower()
        destination = str(target.get("destination", "")).strip()
        if channel == "email" and destination:
            store.db.execute(
                "INSERT INTO watch_delivery_targets(watch_id, channel, destination, active)"
                " VALUES (?,?,?,1) ON CONFLICT (watch_id, channel, destination) DO UPDATE SET active = 1",
                (watch_id, channel, destination),
            )
    return watch_id


def remove_watch(store: Store, watch_id: str) -> int:
    store.db.execute("UPDATE watch_delivery_targets SET active = 0 WHERE watch_id = ?", (watch_id,))
    return store.db.execute("UPDATE watches SET active = 0 WHERE watch_id = ?", (watch_id,))


def list_watches(store: Store) -> list[dict[str, Any]]:
    watches = store.db.query("SELECT * FROM watches WHERE active = 1 ORDER BY section_id")
    for watch in watches:
        watch["delivery_targets"] = store.db.query(
            "SELECT channel, destination FROM watch_delivery_targets"
            " WHERE watch_id = ? AND active = 1 ORDER BY channel, destination",
            (watch["watch_id"],),
        )
    return watches


def raise_alerts(store: Store, new_version_ids: list[str]) -> list[str]:
    """Create one alert per new version of a watched section. Returns the alert ids."""
    watches = {w["section_id"]: w for w in list_watches(store)}
    created: list[str] = []
    for vid in new_version_ids:
        v = store.version(vid)
        if v is None or v.section_id not in watches:
            continue
        dup = store.db.one("SELECT alert_id FROM alerts WHERE new_version_id = ? AND watch_id = ?",
                           (vid, watches[v.section_id]["watch_id"]))
        if dup:
            continue
        history = store.section_history(v.section_id)
        prev = next((h for h in reversed(history) if h.valid_from < v.valid_from), None)
        if prev is not None:
            d = diff_section(store, v.section_id, v.valid_from - timedelta(days=1), v.valid_from)
            summary = (f"§ {v.section_id} changed on {v.valid_from}: {d.words_added} words added, "
                       f"{d.words_removed} removed.")
        else:
            summary = f"§ {v.section_id} first appears on {v.valid_from}."
        if v.fr_citations:
            summary += " Federal Register: " + ", ".join(v.fr_citations) + "."
        aid = uuid.uuid4().hex[:12]
        store.db.execute(
            "INSERT INTO alerts(alert_id, watch_id, section_id, old_version_id, new_version_id, change_date, summary,"
            " fr_citations_json, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (aid, watches[v.section_id]["watch_id"], v.section_id, prev.version_id if prev else None, vid,
             v.valid_from.isoformat(), summary, json.dumps(v.fr_citations), now_iso()))
        created.append(aid)
    return created


def list_alerts(store: Store, unseen_only: bool = False) -> list[dict[str, Any]]:
    sql = "SELECT * FROM alerts" + (" WHERE seen_at IS NULL" if unseen_only else "") + " ORDER BY change_date DESC"
    alerts = store.db.query(sql)
    for alert in alerts:
        alert["deliveries"] = store.db.query(
            "SELECT delivery_id, channel, destination, status, attempts, last_attempt_at, delivered_at, error"
            " FROM alert_deliveries WHERE alert_id = ? ORDER BY channel",
            (alert["alert_id"],),
        )
    return alerts


def mark_seen(store: Store, alert_id: str) -> int:
    return store.db.execute("UPDATE alerts SET seen_at = ? WHERE alert_id = ?", (now_iso(), alert_id))
