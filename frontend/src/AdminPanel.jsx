import React, { useEffect, useState } from "react";
import {
  addAdminWatch,
  fetchPlannedSnapshots,
  fetchSnapshots,
  fetchFederalRegister,
  deliverAdminAlerts,
  getAlertDeliveryStatus,
  getAdminAlerts,
  getAdminUsers,
  getAdminOverview,
  getAdminSnapshots,
  getAdminSections,
  getAdminWatches,
  getDiff,
  markAdminAlertSeen,
  planSnapshots,
  rebuildSnapshots,
  refreshAmendmentDates,
  removeAdminWatch,
  restoreSnapshot,
  retireSnapshot,
  retryAdminAlertDelivery,
  upsertAdminUser,
} from "./api";

const card = { border: "1px solid #ccc", borderRadius: 6, padding: "1rem", marginBottom: "1rem" };
const button = { padding: "0.4rem 0.75rem" };

export default function AdminPanel({ role = "admin" }) {
  const [overview, setOverview] = useState(null);
  const [part, setPart] = useState("1026");
  const [tab, setTab] = useState("snapshots");
  const [snapshots, setSnapshots] = useState([]);
  const [watches, setWatches] = useState([]);
  const [alerts, setAlerts] = useState([]);
  const [deliveryStatus, setDeliveryStatus] = useState(null);
  const [users, setUsers] = useState([]);
  const [userName, setUserName] = useState("");
  const [userPassword, setUserPassword] = useState("");
  const [userRole, setUserRole] = useState("viewer");
  const [sectionIds, setSectionIds] = useState([]);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const [start, setStart] = useState("2021-01-01");
  const [end, setEnd] = useState("2026-09-01");
  const [maxDates, setMaxDates] = useState(12);
  const [dates, setDates] = useState("");
  const [retireReason, setRetireReason] = useState("");
  const [retireTarget, setRetireTarget] = useState("");
  const [watchSection, setWatchSection] = useState("");
  const [watchLabel, setWatchLabel] = useState("");
  const [watchBy, setWatchBy] = useState("");
  const [watchEmails, setWatchEmails] = useState("");
  const [diffSection, setDiffSection] = useState("");
  const [diffFrom, setDiffFrom] = useState("");
  const [diffTo, setDiffTo] = useState("");
  const [diff, setDiff] = useState(null);

  const refresh = async () => {
    setError("");
    try {
      const [o, s, w, a, ids, ds] = await Promise.all([
        getAdminOverview(),
        getAdminSnapshots(part),
        getAdminWatches(),
        getAdminAlerts(false),
        getAdminSections(part),
        getAlertDeliveryStatus(),
      ]);
      setOverview(o);
      setSnapshots(s.snapshots);
      setWatches(w.watches);
      setAlerts(a.alerts);
      setSectionIds(ids.section_ids);
      setDeliveryStatus(ds);
      if (role === "admin") {
        const u = await getAdminUsers();
        setUsers(u.users);
      }
    } catch (e) {
      setError(e.message);
    }
  };

  useEffect(() => { refresh(); }, [part]);

  const run = async (label, action) => {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const result = await action();
      setMessage(typeof result === "object" ? `${label}: ${JSON.stringify(result)}` : `${label}: completed`);
      await refresh();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };

  const fetchExplicit = () => {
    const parsed = dates.split(",").map((d) => d.trim()).filter(Boolean);
    run("Snapshot fetch", () => fetchSnapshots(part, parsed));
  };

  const loadDiff = () => run("Diff", () => getDiff(diffSection, diffFrom, diffTo).then(setDiff));

  return (
    <div>
      <h2>Administration</h2>
      {overview && (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: "0.75rem", marginBottom: "1rem" }}>
          {Object.entries(overview.counts).slice(0, 6).map(([name, count]) => (
            <div key={name} style={{ ...card, marginBottom: 0 }}>
              <strong>{name.replaceAll("_", " ")}</strong>
              <div style={{ fontSize: "1.5rem" }}>{count}</div>
            </div>
          ))}
        </div>
      )}

      <label style={{ display: "inline-block", marginRight: "1rem", marginBottom: "1rem" }}>
        Part{" "}
        <input value={part} onChange={(e) => setPart(e.target.value)} pattern="[0-9]{4}" style={{ padding: "0.4rem" }} />
      </label>
      <div style={{ display: "flex", gap: "0.5rem", marginBottom: "1rem", flexWrap: "wrap" }}>
        {["snapshots", "watches", "alerts", "diff", ...(role === "admin" ? ["users"] : [])].map((name) => (
          <button key={name} type="button" style={{ ...button, fontWeight: tab === name ? "bold" : "normal" }} onClick={() => setTab(name)}>
            {name[0].toUpperCase() + name.slice(1)}
          </button>
        ))}
      </div>

      {message && <p style={{ color: "#166534" }}>{message}</p>}
      {error && <p style={{ color: "#b91c1c" }}>{error}</p>}

      {tab === "snapshots" && (
        <>
          <div style={card}>
            <strong>Fetch and maintenance</strong>
            <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap", marginTop: "0.75rem" }}>
              <button disabled={busy} style={button} onClick={() => run("Amendment dates", () => refreshAmendmentDates(part))}>Refresh amendment dates</button>
              <button disabled={busy} style={button} onClick={() => run("Federal Register", () => fetchFederalRegister(part))}>Fetch Federal Register</button>
              <button disabled={busy} style={button} onClick={() => run("Rebuild", () => rebuildSnapshots(part))}>Rebuild versions</button>
            </div>
            <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap", marginTop: "0.75rem" }}>
              <label>Start <input type="date" value={start} onChange={(e) => setStart(e.target.value)} /></label>
              <label>End <input type="date" value={end} onChange={(e) => setEnd(e.target.value)} /></label>
              <label>Max <input type="number" min="2" max="50" value={maxDates} onChange={(e) => setMaxDates(Number(e.target.value))} /></label>
              <button disabled={busy} style={button} onClick={() => run("Plan", () => planSnapshots(part, start, end, maxDates))}>Plan dates</button>
              <button disabled={busy} style={button} onClick={() => run("Fetch planned", () => fetchPlannedSnapshots(part, start, end, maxDates))}>Fetch planned</button>
            </div>
            <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap", marginTop: "0.75rem" }}>
              <input aria-label="Explicit snapshot dates" value={dates} onChange={(e) => setDates(e.target.value)} placeholder="2024-01-01, 2025-01-01" style={{ flexGrow: 1, minWidth: 220, padding: "0.4rem" }} />
              <button disabled={busy || !dates.trim()} style={button} onClick={fetchExplicit}>Fetch dates</button>
            </div>
          </div>

          <div style={card}>
            <strong>Snapshots</strong>
            {snapshots.length === 0 && <p>No snapshots loaded.</p>}
            {snapshots.map((s) => (
              <div key={s.snapshot_id} style={{ borderTop: "1px solid #eee", padding: "0.75rem 0", display: "flex", justifyContent: "space-between", gap: "1rem", flexWrap: "wrap" }}>
                <div>
                  <strong>{s.snapshot_date}</strong> · {s.status} · {s.n_sections} sections · {Math.round(s.xml_bytes / 1024)} KB
                  {s.retired_reason && <div>Retired: {s.retired_reason}</div>}
                </div>
                <div style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
                  {s.status === "active" ? (
                    <>
                      <input value={retireTarget === s.snapshot_id ? retireReason : ""} onFocus={() => setRetireTarget(s.snapshot_id)} onChange={(e) => { setRetireTarget(s.snapshot_id); setRetireReason(e.target.value); }} placeholder="Retire reason" />
                      <button disabled={busy || retireTarget !== s.snapshot_id || !retireReason.trim()} style={button} onClick={() => run("Retire", () => retireSnapshot(s.snapshot_id, retireReason))}>Retire</button>
                    </>
                  ) : (
                    <button disabled={busy} style={button} onClick={() => run("Restore", () => restoreSnapshot(s.snapshot_id))}>Restore</button>
                  )}
                </div>
              </div>
            ))}
          </div>
        </>
      )}

      {tab === "watches" && (
        <>
          <div style={card}>
            <strong>Add watched section</strong>
            <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap", marginTop: "0.75rem" }}>
              <select value={watchSection} onChange={(e) => setWatchSection(e.target.value)} style={{ minWidth: 180 }}>
                <option value="">Select section</option>
                {sectionIds.map((id) => <option key={id} value={id}>{id}</option>)}
              </select>
              <input value={watchLabel} onChange={(e) => setWatchLabel(e.target.value)} placeholder="Label" />
              <input value={watchBy} onChange={(e) => setWatchBy(e.target.value)} placeholder="Created by" />
              <input value={watchEmails} onChange={(e) => setWatchEmails(e.target.value)} placeholder="Email recipients (comma-separated)" style={{ minWidth: 220 }} />
              <button disabled={busy || !watchSection} style={button} onClick={() => run("Watch", () => addAdminWatch(
                watchSection,
                watchLabel,
                watchBy,
                watchEmails.split(",").map((email) => email.trim()).filter(Boolean),
              ))}>Watch section</button>
            </div>
          </div>
          <div style={card}>
            <strong>Watched sections</strong>
            {watches.length === 0 && <p>No watched sections.</p>}
            {watches.map((w) => (
              <div key={w.watch_id} style={{ borderTop: "1px solid #eee", padding: "0.75rem 0", display: "flex", justifyContent: "space-between" }}>
                <div><strong>§ {w.section_id}</strong>{w.label ? ` · ${w.label}` : ""}</div>
                <button disabled={busy} style={button} onClick={() => run("Remove watch", () => removeAdminWatch(w.watch_id))}>Remove</button>
              </div>
            ))}
          </div>
        </>
      )}

      {tab === "alerts" && (
        <div style={card}>
          <strong>Change alerts</strong>
          {deliveryStatus && (
            <p style={{ fontSize: "0.875rem", color: "#555" }}>
              Delivery: {deliveryStatus.sent} sent · {deliveryStatus.pending} pending or failed
            </p>
          )}
          <button disabled={busy} style={{ ...button, marginBottom: "0.75rem" }} onClick={() => run("Deliver", () => deliverAdminAlerts())}>Deliver pending</button>
          {alerts.length === 0 && <p>No alerts.</p>}
          {alerts.map((a) => (
            <div key={a.alert_id} style={{ borderTop: "1px solid #eee", padding: "0.75rem 0", display: "flex", justifyContent: "space-between", gap: "1rem" }}>
              <div>
                <strong>§ {a.section_id}</strong> · {a.change_date}
                <div>{a.summary}</div>
                {a.deliveries && a.deliveries.map((d) => (
                  <div key={d.delivery_id} style={{ marginTop: "0.35rem", fontSize: "0.875rem" }}>
                    {d.channel}: {d.destination} · <strong>{d.status}</strong>
                    {d.status === "failed" && d.error && <> · {d.error}</>}
                    {d.status === "failed" && (
                      <button disabled={busy} style={{ ...button, marginLeft: "0.5rem" }} onClick={() => run("Retry delivery", () => retryAdminAlertDelivery(d.delivery_id))}>Retry</button>
                    )}
                  </div>
                ))}
              </div>
              <div style={{ display: "flex", gap: "0.5rem", alignItems: "flex-start" }}>
                <button disabled={busy} style={button} onClick={() => run("Deliver alert", () => deliverAdminAlerts(a.alert_id))}>Deliver</button>
                {!a.seen_at && (
                  <button disabled={busy} style={button} onClick={() => run("Mark seen", () => markAdminAlertSeen(a.alert_id))}>Mark seen</button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}

      {tab === "users" && role === "admin" && (
        <div style={card}>
          <strong>User accounts</strong>
          <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap", marginTop: "0.75rem" }}>
            <input value={userName} onChange={(e) => setUserName(e.target.value)} placeholder="Username" />
            <input type="password" value={userPassword} onChange={(e) => setUserPassword(e.target.value)} placeholder="Password (8+ chars)" />
            <select value={userRole} onChange={(e) => setUserRole(e.target.value)}>
              <option value="viewer">viewer</option>
              <option value="analyst">analyst</option>
              <option value="admin">admin</option>
            </select>
            <button disabled={busy || !userName || (userPassword && userPassword.length < 8)} style={button} onClick={() => run("Save user", () => upsertAdminUser(userName, userPassword, userRole, true))}>Create / update</button>
          </div>
          {users.map((u) => (
            <div key={u.username} style={{ borderTop: "1px solid #eee", padding: "0.75rem 0", display: "flex", justifyContent: "space-between" }}>
              <div><strong>{u.username}</strong> · {u.role} · {u.active ? "active" : "disabled"}</div>
              {u.active ? (
                <button disabled={busy} style={button} onClick={() => run("Disable user", () => upsertAdminUser(u.username, null, u.role, false))}>Disable</button>
              ) : (
                <button disabled={busy} style={button} onClick={() => run("Enable user", () => upsertAdminUser(u.username, null, u.role, true))}>Enable</button>
              )}
            </div>
          ))}
        </div>
      )}

      {tab === "diff" && (
        <div style={card}>
          <strong>Section diff</strong>
          <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap", marginTop: "0.75rem" }}>
            <select value={diffSection} onChange={(e) => setDiffSection(e.target.value)}>
              <option value="">Select section</option>
              {sectionIds.map((id) => <option key={id} value={id}>{id}</option>)}
            </select>
            <label>From <input type="date" value={diffFrom} onChange={(e) => setDiffFrom(e.target.value)} /></label>
            <label>To <input type="date" value={diffTo} onChange={(e) => setDiffTo(e.target.value)} /></label>
            <button disabled={busy || !diffSection || !diffFrom || !diffTo} style={button} onClick={loadDiff}>Compare</button>
          </div>
          {diff && (
            <div style={{ marginTop: "1rem" }}>
              <p>Status: <strong>{diff.status}</strong> · +{diff.words_added} / -{diff.words_removed} words</p>
              {diff.ops && <p style={{ whiteSpace: "pre-wrap" }}>{diff.unified}</p>}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
