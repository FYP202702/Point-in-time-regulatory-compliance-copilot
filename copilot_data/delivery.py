"""Durable Slack and SMTP delivery for change alerts."""
from __future__ import annotations

import json
import smtplib
import ssl
import uuid
import urllib.request
from email.message import EmailMessage
from typing import Any

from .config import DataSettings
from .store import Store, now_iso


def queue_alert_deliveries(store: Store, alert_ids: list[str], settings: DataSettings) -> int:
    """Create delivery jobs for the configured channels and watched-section email targets."""
    queued = 0
    for alert_id in alert_ids:
        alert = store.db.one("SELECT * FROM alerts WHERE alert_id = ?", (alert_id,))
        if not alert:
            continue
        destinations: list[tuple[str, str]] = []
        if settings.alert_slack_webhook_url:
            destinations.append(("slack", "configured webhook"))
        for recipient in settings.alert_email_recipients:
            destinations.append(("email", recipient))
        targets = store.db.query(
            "SELECT channel, destination FROM watch_delivery_targets"
            " WHERE watch_id = ? AND active = 1",
            (alert["watch_id"],),
        )
        destinations.extend(
            (str(row["channel"]).lower(), str(row["destination"]))
            for row in targets
            if str(row["channel"]).lower() == "email"
        )
        for channel, destination in sorted(set(destinations)):
            n = store.db.execute(
                "INSERT INTO alert_deliveries(delivery_id, alert_id, channel, destination, status, attempts, created_at)"
                " VALUES (?,?,?,?, 'pending', 0, ?) "
                "ON CONFLICT (alert_id, channel, destination) DO NOTHING",
                (uuid.uuid4().hex[:12], alert_id, channel, destination, now_iso()),
            )
            queued += n
    return queued


def delivery_status(store: Store) -> dict[str, Any]:
    rows = store.db.query(
        "SELECT status, channel, COUNT(*) AS count FROM alert_deliveries"
        " GROUP BY status, channel ORDER BY status, channel"
    )
    pending = sum(int(r["count"]) for r in rows if r["status"] in {"pending", "failed"})
    sent = sum(int(r["count"]) for r in rows if r["status"] == "sent")
    return {"pending": pending, "sent": sent, "by_status": rows}


def retry_delivery(store: Store, delivery_id: str) -> bool:
    n = store.db.execute(
        "UPDATE alert_deliveries SET status = 'pending', attempts = 0, error = NULL,"
        " last_attempt_at = NULL, delivered_at = NULL WHERE delivery_id = ?",
        (delivery_id,),
    )
    return n == 1


def send_slack(webhook_url: str, alert: dict[str, Any]) -> None:
    subject = f"Compliance Copilot: § {alert['section_id']} changed"
    citations = ", ".join(json.loads(alert["fr_citations_json"])) if alert["fr_citations_json"] else ""
    text = f"*{subject}*\n{alert['summary']}"
    if citations:
        text += f"\nFederal Register: {citations}"
    payload = json.dumps({"text": text}).encode("utf-8")
    request = urllib.request.Request(
        webhook_url,
        data=payload,
        headers={"Content-Type": "application/json", "User-Agent": "compliance-copilot/1.0"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        if response.status < 200 or response.status >= 300:
            raise RuntimeError(f"Slack returned HTTP {response.status}")


def send_email(settings: DataSettings, recipient: str, alert: dict[str, Any]) -> None:
    if not settings.alert_smtp_host or not settings.alert_smtp_from:
        raise RuntimeError("SMTP_HOST and SMTP_FROM are required")
    message = EmailMessage()
    message["From"] = settings.alert_smtp_from
    message["To"] = recipient
    message["Subject"] = f"Compliance Copilot: § {alert['section_id']} changed"
    message.set_content(
        f"{alert['summary']}\n\nChange date: {alert['change_date']}\n"
        f"Section: {alert['section_id']}\n"
        f"Alert ID: {alert['alert_id']}"
    )
    context = ssl.create_default_context()
    if settings.alert_smtp_use_tls:
        with smtplib.SMTP(settings.alert_smtp_host, settings.alert_smtp_port, timeout=30) as smtp:
            smtp.ehlo()
            smtp.starttls(context=context)
            smtp.ehlo()
            if settings.alert_smtp_username:
                smtp.login(settings.alert_smtp_username, settings.alert_smtp_password or "")
            smtp.send_message(message)
    else:
        with smtplib.SMTP_SSL(settings.alert_smtp_host, settings.alert_smtp_port, context=context, timeout=30) as smtp:
            if settings.alert_smtp_username:
                smtp.login(settings.alert_smtp_username, settings.alert_smtp_password or "")
            smtp.send_message(message)


def deliver_pending_alerts(store: Store, settings: DataSettings) -> dict[str, int]:
    rows = store.db.query(
        "SELECT * FROM alert_deliveries"
        " WHERE status IN ('pending','failed') AND attempts < ?"
        " ORDER BY created_at",
        (settings.alert_max_attempts,),
    )
    sent = 0
    failed = 0
    for delivery in rows:
        alert = store.db.one("SELECT * FROM alerts WHERE alert_id = ?", (delivery["alert_id"],))
        if not alert:
            continue
        attempts = int(delivery["attempts"]) + 1
        now = now_iso()
        try:
            if delivery["channel"] == "slack":
                if not settings.alert_slack_webhook_url:
                    raise RuntimeError("ALERT_SLACK_WEBHOOK_URL is not configured")
                send_slack(settings.alert_slack_webhook_url, alert)
            elif delivery["channel"] == "email":
                send_email(settings, delivery["destination"], alert)
            else:
                raise RuntimeError(f"Unsupported delivery channel: {delivery['channel']}")
            store.db.execute(
                "UPDATE alert_deliveries SET status='sent', attempts=?, last_attempt_at=?,"
                " delivered_at=?, error=NULL WHERE delivery_id=?",
                (attempts, now, now, delivery["delivery_id"]),
            )
            sent += 1
        except Exception as exc:
            status = "failed" if attempts >= settings.alert_max_attempts else "pending"
            error = f"{type(exc).__name__}: {exc}"[:2000]
            store.db.execute(
                "UPDATE alert_deliveries SET status=?, attempts=?, last_attempt_at=?, error=?"
                " WHERE delivery_id=?",
                (status, attempts, now, error, delivery["delivery_id"]),
            )
            failed += 1
    return {"attempted": sent + failed, "sent": sent, "failed": failed}
