"""
Command line for the data lane:   python -m copilot_data.cli <command> [options]

  init-db                               create the tables (safe to re-run)
  check-db                              connect and print what is stored
  titles                                eCFR titles.json summary for our title
  amendment-dates --part 1026           eCFR /versions -> amendment_dates table
  plan --part 1026 --start D --end D    dates worth fetching (needs amendment-dates first)
  fetch --part 1026 --date D [--date D ...]
  fetch-planned --part 1026 --start D --end D [--max 12]
  fr-fetch --part 1026                  Federal Register rules for the part
  rebuild --part 1026                   versions + amendment links + alerts
  snapshots [--part 1026]               list snapshots
  retire SNAPSHOT_ID --reason TEXT      retire a snapshot and rebuild
  restore SNAPSHOT_ID                   re-activate a retired snapshot and rebuild
  diff --part 1026 --from D --to D [--section 1026.18] [--json]
  watch-add 1026.18 [--label L]  |  watch-list  |  watch-remove WATCH_ID
  alerts [--unseen]  |  alert-seen ALERT_ID
  alert-deliver                         retry pending alert deliveries
  alert-delivery-status                 show delivery job counts
  alert-delivery-retry DELIVERY_ID      reset a delivery job for another attempt
  export [--part 1026]                  write data/section_versions.jsonl + .meta.json for Brian
  storage                               disk and dedup report
  sql "SELECT ..."                      run a read-only query on whichever database COPILOT_DB_URL points at
  reset-amendment-dates --part 1026     delete the part's eCFR amendment dates (week-10 experiment), then rebuild
  gate-week1 --part 1026 --date D --date D --date D --date D
                                        brief's week-1 gate: >=4 snapshots over >=2 years,
                                        parsed into sections, diff count earliest vs latest
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date

from copilot_shared.envfile import load_dotenv

from .alerts import add_watch, list_alerts, list_watches, mark_seen, remove_watch
from .config import DataSettings
from .db import connect
from .diff import diff_part, diff_section
from .delivery import deliver_pending_alerts, delivery_status, retry_delivery
from .export import export_versions
from .snapshot_manager import SnapshotManager
from .store import Store


def _d(s: str) -> date:
    return date.fromisoformat(s)


def open_store(settings: DataSettings) -> Store:
    store = Store(connect(settings.db_url))
    store.init_schema()
    return store


def run_readonly_sql(store: Store, query: str) -> list[dict]:
    """Inspect the database the same way on SQLite and PostgreSQL. Only single SELECT statements are allowed."""
    q = query.strip().rstrip(";")
    if not q.lower().startswith("select") or ";" in q:
        raise SystemExit("only a single SELECT statement is allowed here")
    return store.db.query(q)


def gate_week1(mgr: SnapshotManager, part: str, dates: list[date]) -> dict:
    dates = sorted(set(dates))
    if len(dates) < 4:
        raise SystemExit("week-1 gate needs at least four dates")
    if (dates[-1] - dates[0]).days < 730:
        raise SystemExit("week-1 gate needs the dates to span at least two years")
    try:
        mgr.refresh_amendment_dates(part)
    except Exception as exc:  # the gate is about snapshots; amendment dates only sharpen intervals
        print(f"(amendment dates unavailable: {exc}; intervals will use snapshot dates)")
    fetched = [mgr.fetch_snapshot(part, d) for d in dates]
    result = mgr.rebuild(part)
    pd = diff_part(mgr.store, part, dates[0], dates[-1])
    report = {
        "part": part,
        "snapshots": [{"date": d.isoformat(), "sections": f["sections"], "bytes": f["bytes"]} for d, f in zip(dates, fetched)],
        "versions": result.n_versions,
        "diff_earliest_vs_latest": {"from": dates[0].isoformat(), "to": dates[-1].isoformat(), **pd.counts},
        "warnings": result.warnings[:20],
    }
    return report


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="copilot_data")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init-db")
    sub.add_parser("check-db")
    sub.add_parser("titles")
    for name in ("amendment-dates", "fr-fetch", "rebuild"):
        sub.add_parser(name).add_argument("--part", required=True)
    p = sub.add_parser("plan"); p.add_argument("--part", required=True); p.add_argument("--start", type=_d, required=True)
    p.add_argument("--end", type=_d, required=True); p.add_argument("--max", type=int, default=12)
    p = sub.add_parser("fetch"); p.add_argument("--part", required=True); p.add_argument("--date", type=_d, action="append", required=True)
    p = sub.add_parser("fetch-planned"); p.add_argument("--part", required=True); p.add_argument("--start", type=_d, required=True)
    p.add_argument("--end", type=_d, required=True); p.add_argument("--max", type=int, default=12)
    p = sub.add_parser("snapshots"); p.add_argument("--part")
    p = sub.add_parser("retire"); p.add_argument("snapshot_id"); p.add_argument("--reason", required=True)
    p = sub.add_parser("restore"); p.add_argument("snapshot_id")
    p = sub.add_parser("diff"); p.add_argument("--part", required=True); p.add_argument("--from", dest="d1", type=_d, required=True)
    p.add_argument("--to", dest="d2", type=_d, required=True); p.add_argument("--section"); p.add_argument("--json", action="store_true")
    p = sub.add_parser("watch-add"); p.add_argument("section_id"); p.add_argument("--label"); p.add_argument("--by")
    p.add_argument("--email", action="append", dest="emails", help="Email recipient for this watch")
    sub.add_parser("watch-list")
    p = sub.add_parser("watch-remove"); p.add_argument("watch_id")
    p = sub.add_parser("alerts"); p.add_argument("--unseen", action="store_true")
    p = sub.add_parser("alert-seen"); p.add_argument("alert_id")
    sub.add_parser("alert-deliver")
    sub.add_parser("alert-delivery-status")
    p = sub.add_parser("alert-delivery-retry"); p.add_argument("delivery_id")
    p = sub.add_parser("export"); p.add_argument("--part", action="append")
    sub.add_parser("storage")
    p = sub.add_parser("sql"); p.add_argument("query")
    p = sub.add_parser("reset-amendment-dates"); p.add_argument("--part", required=True)
    p = sub.add_parser("gate-week1"); p.add_argument("--part", required=True); p.add_argument("--date", type=_d, action="append", required=True)
    args = ap.parse_args(argv)
    load_dotenv()          # reads ./.env (works the same on Windows, macOS, Linux)

    s = DataSettings()
    store = open_store(s)
    mgr = SnapshotManager(store, settings=s)
    out: object

    if args.cmd == "init-db":
        out = {"ok": True, "db": s.db_url.split("@")[-1], "kind": store.db.kind}
    elif args.cmd == "check-db":
        out = {"ping": store.db.ping(), "kind": store.db.kind, "counts": store.counts(),
               "coverage": [str(x) for x in store.coverage()]}
    elif args.cmd == "titles":
        out = mgr.ecfr.title_info(s.title)
    elif args.cmd == "amendment-dates":
        out = {"rows": mgr.refresh_amendment_dates(args.part),
               "distinct_dates": len(store.distinct_amendment_dates(args.part))}
    elif args.cmd == "plan":
        out = [d.isoformat() for d in mgr.plan_dates(args.part, args.start, args.end, args.max)]
    elif args.cmd == "fetch":
        out = [mgr.fetch_snapshot(args.part, d) for d in args.date]
    elif args.cmd == "fetch-planned":
        out = mgr.fetch_planned(args.part, args.start, args.end, args.max)
    elif args.cmd == "fr-fetch":
        out = {"documents": mgr.fetch_federal_register(args.part)}
    elif args.cmd == "rebuild":
        r = mgr.rebuild(args.part)
        out = {"versions": r.n_versions, "added": len(r.changes.added), "removed": len(r.changes.removed),
               "changed": len(r.changes.changed), "links": r.link_stats, "alerts": len(r.alerts_created),
               "warnings": r.warnings}
    elif args.cmd == "snapshots":
        out = [{k: row[k] for k in ("snapshot_id", "snapshot_date", "status", "n_sections", "xml_bytes", "licence")}
               for row in store.list_snapshots(args.part)]
    elif args.cmd == "retire":
        r = mgr.retire_snapshot(args.snapshot_id, args.reason)
        out = {"versions": r.n_versions, "removed": r.changes.removed, "added": r.changes.added, "warnings": r.warnings}
    elif args.cmd == "restore":
        r = mgr.restore_snapshot(args.snapshot_id)
        out = {"versions": r.n_versions, "added": r.changes.added}
    elif args.cmd == "diff":
        if args.section:
            d = diff_section(store, args.section, args.d1, args.d2)
            out = d.to_dict() if args.json else {"status": d.status, "+words": d.words_added, "-words": d.words_removed,
                                                 "unified": d.unified, "amendments": d.amendments}
        else:
            pdiff = diff_part(store, args.part, args.d1, args.d2)
            out = pdiff.to_dict() if args.json else {"counts": pdiff.counts,
                                                     "changed": [(x.section_id, x.status) for x in pdiff.sections]}
    elif args.cmd == "watch-add":
        targets = [{"channel": "email", "destination": email} for email in (args.emails or [])]
        out = {"watch_id": add_watch(store, args.section_id, args.label, args.by, targets)}
    elif args.cmd == "watch-list":
        out = list_watches(store)
    elif args.cmd == "watch-remove":
        out = {"removed": remove_watch(store, args.watch_id)}
    elif args.cmd == "alerts":
        out = list_alerts(store, args.unseen)
    elif args.cmd == "alert-seen":
        out = {"updated": mark_seen(store, args.alert_id)}
    elif args.cmd == "alert-deliver":
        out = deliver_pending_alerts(store, s)
    elif args.cmd == "alert-delivery-status":
        out = delivery_status(store)
    elif args.cmd == "alert-delivery-retry":
        out = {"retried": retry_delivery(store, args.delivery_id)}
    elif args.cmd == "export":
        out = export_versions(store, parts=args.part)
    elif args.cmd == "storage":
        out = mgr.storage_report()
    elif args.cmd == "sql":
        out = run_readonly_sql(store, args.query)
    elif args.cmd == "reset-amendment-dates":
        n = store.db.execute("DELETE FROM amendment_dates WHERE part = ?", (args.part,))
        out = {"deleted": n, "next": f"python -m copilot_data.cli rebuild --part {args.part}"}
    elif args.cmd == "gate-week1":
        out = gate_week1(mgr, args.part, args.date)
    else:  # pragma: no cover
        ap.error(args.cmd)
    json.dump(out, sys.stdout, indent=2, default=str)
    print()


if __name__ == "__main__":
    main()
