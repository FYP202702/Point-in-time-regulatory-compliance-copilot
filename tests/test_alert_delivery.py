from copilot_data.alerts import add_watch, list_alerts
from copilot_data.config import DataSettings
from copilot_data.delivery import (
    delivery_status,
    deliver_pending_alerts,
    queue_alert_deliveries,
    retry_delivery,
)
from test_data_versioning import make_mgr


def _alert(store):
    watch_id = add_watch(store, "9001.4", "threshold", "admin")
    store.db.execute(
        "INSERT INTO alerts(alert_id, watch_id, section_id, old_version_id, new_version_id,"
        " change_date, summary, fr_citations_json, created_at)"
        " VALUES (?,?,?,?,?,?,?,?,?)",
        ("alert-1", watch_id, "9001.4", None, "9001.4@2026-09-01",
         "2026-09-01", "Section changed", "[]", "2026-09-01T00:00:00Z"),
    )
    return "alert-1"


def test_queue_and_deliver_slack_and_email(monkeypatch):
    mgr = make_mgr()
    alert_id = _alert(mgr.store)
    settings = DataSettings(
        alert_slack_webhook_url="https://hooks.example.test/services/test",
        alert_email_recipients=("ops@example.com",),
        alert_max_attempts=3,
    )
    assert queue_alert_deliveries(mgr.store, [alert_id], settings) == 2
    sent_slack = []
    sent_email = []
    monkeypatch.setattr("copilot_data.delivery.send_slack",
                        lambda url, alert: sent_slack.append((url, alert["alert_id"])))
    monkeypatch.setattr("copilot_data.delivery.send_email",
                        lambda s, recipient, alert: sent_email.append((recipient, alert["alert_id"])))

    result = deliver_pending_alerts(mgr.store, settings)
    assert result == {"attempted": 2, "sent": 2, "failed": 0}
    assert sent_slack == [("https://hooks.example.test/services/test", "alert-1")]
    assert sent_email == [("ops@example.com", "alert-1")]
    assert delivery_status(mgr.store)["sent"] == 2
    assert list_alerts(mgr.store)[0]["deliveries"][0]["status"] == "sent"


def test_failed_delivery_retries_and_stops_at_max(monkeypatch):
    mgr = make_mgr()
    alert_id = _alert(mgr.store)
    settings = DataSettings(
        alert_slack_webhook_url="https://hooks.example.test/services/test",
        alert_max_attempts=2,
    )
    queue_alert_deliveries(mgr.store, [alert_id], settings)
    monkeypatch.setattr("copilot_data.delivery.send_slack",
                        lambda url, alert: (_ for _ in ()).throw(RuntimeError("temporary failure")))

    first = deliver_pending_alerts(mgr.store, settings)
    assert first["failed"] == 1
    status = mgr.store.db.one(
        "SELECT status, attempts, error FROM alert_deliveries WHERE alert_id = ?",
        (alert_id,),
    )
    assert status["status"] == "pending" and status["attempts"] == 1

    second = deliver_pending_alerts(mgr.store, settings)
    assert second["failed"] == 1
    status = mgr.store.db.one(
        "SELECT status, attempts FROM alert_deliveries WHERE alert_id = ?",
        (alert_id,),
    )
    assert status["status"] == "failed" and status["attempts"] == 2

    deliveries = mgr.store.db.query("SELECT delivery_id FROM alert_deliveries WHERE alert_id = ?", (alert_id,))
    assert retry_delivery(mgr.store, deliveries[0]["delivery_id"])
    retried = mgr.store.db.one(
        "SELECT status, attempts, error FROM alert_deliveries WHERE delivery_id = ?",
        (deliveries[0]["delivery_id"],),
    )
    assert retried == {"status": "pending", "attempts": 0, "error": None}
