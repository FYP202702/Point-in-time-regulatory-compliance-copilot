import React, { useEffect, useState } from "react";
import {
  addAdminWatch,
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
  const [part, setPart] = useState("1002");
  const [tab, setTab] = useState("snapshots");
  const [snapshots, setSnapshots] = useState([]);
  const [snapshotFilter, setSnapshotFilter] = useState("all");
  const [plannedDates, setPlannedDates] = useState([]);
  const [selectedDates, setSelectedDates] = useState([]);
  const [explicitDate, setExplicitDate] = useState("");
  const [snapshotDetails, setSnapshotDetails] = useState({});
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

  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [maxDates, setMaxDates] = useState(12);
  const [retireReasons, setRetireReasons] = useState({});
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
      const o = await getAdminOverview();
      const activePart = o.parts.includes(part) ? part : (o.parts[0] || "");
      if (activePart !== part) setPart(activePart);
      const [s, w, a, ids, ds] = await Promise.all([
        getAdminSnapshots(activePart),
        getAdminWatches(),
        getAdminAlerts(false),
        getAdminSections(activePart),
        getAlertDeliveryStatus(),
      ]);
      setOverview(o);
      setStart((current) => current || o.coverage.start || "2021-01-01");
      setEnd((current) => current || o.coverage.end || new Date().toISOString().slice(0, 10));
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

  useEffect(() => { refresh(); }, [part, snapshotFilter]);
  useEffect(() => {
    setPlannedDates([]);
    setSelectedDates([]);
  }, [part]);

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

  const createPlan = () => run("Plan", async () => {
    const result = await planSnapshots(part, start, end, maxDates);
    setPlannedDates(result.dates);
    setSelectedDates(result.dates);
    return result;
  });

  const addExplicitDate = () => {
    if (explicitDate && !selectedDates.includes(explicitDate)) {
      setSelectedDates((current) => [...current, explicitDate].sort());
    }
    setExplicitDate("");
  };

  const toggleSelectedDate = (snapshotDate) => {
    setSelectedDates((current) =>
      current.includes(snapshotDate)
        ? current.filter((value) => value !== snapshotDate)
        : [...current, snapshotDate].sort()
    );
  };

  const fetchSelectedDates = () => run("Snapshot fetch", async () => {
    const result = await fetchSnapshots(part, selectedDates);
    return { ...result, note: "Rebuild versions to include them in query results." };
  });

  const loadDiff = () => run("Diff", () => getDiff(diffSection, diffFrom, diffTo).then(setDiff));
  const canManageSnapshots = role === "admin";
  const visibleSnapshots = snapshots.filter((snapshot) =>
    snapshotFilter === "all" || snapshot.status === snapshotFilter
  );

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
        <select value={part} onChange={(e) => setPart(e.target.value)} style={{ padding: "0.4rem" }}>
          {(overview?.parts || []).map((configuredPart) => (
            <option key={configuredPart} value={configuredPart}>{configuredPart}</option>
          ))}
        </select>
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
              {canManageSnapshots && (
                <>
                  <button disabled={busy} style={button} onClick={() => run("Amendment dates", () => refreshAmendmentDates(part))}>Refresh amendment dates</button>
                  <button disabled={busy} style={button} onClick={() => run("Federal Register", () => fetchFederalRegister(part))}>Fetch Federal Register</button>
                  <button disabled={busy} style={button} onClick={() => run("Rebuild", () => rebuildSnapshots(part))}>Rebuild versions</button>
                </>
              )}
            </div>
            <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap", marginTop: "0.75rem" }}>
              <label>Start <input type="date" value={start} max={end || undefined} onChange={(e) => setStart(e.target.value)} /></label>
              <label>End <input type="date" value={end} min={start || undefined} max={new Date().toISOString().slice(0, 10)} onChange={(e) => setEnd(e.target.value)} /></label>
              <label>Maximum dates <input type="number" min="2" max="50" value={maxDates} onChange={(e) => setMaxDates(Number(e.target.value))} /></label>
              <button disabled={busy || !part || !start || !end || start > end} style={button} onClick={createPlan}>Plan dates</button>
            </div>
            <p style={{ fontSize: "0.8rem", color: "#666", marginBottom: 0 }}>
              Planning uses known amendment dates. If the date limit is reached, intermediate dates are sampled and validity intervals may be approximate.
            </p>
            <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap", marginTop: "0.75rem" }}>
              <label>Add a snapshot date <input type="date" value={explicitDate} max={new Date().toISOString().slice(0, 10)} onChange={(e) => setExplicitDate(e.target.value)} /></label>
              <button disabled={!explicitDate || selectedDates.includes(explicitDate)} style={button} onClick={addExplicitDate}>Add date</button>
            </div>
            {plannedDates.length > 0 && (
              <div style={{ marginTop: "1rem", padding: "0.75rem", background: "#f8fafc", borderRadius: 4 }}>
                <strong>Planned snapshot dates</strong>
                <div style={{ display: "flex", gap: "0.5rem 1rem", flexWrap: "wrap", marginTop: "0.5rem" }}>
                  {plannedDates.map((snapshotDate) => (
                    <label key={snapshotDate}>
                      <input type="checkbox" checked={selectedDates.includes(snapshotDate)} onChange={() => toggleSelectedDate(snapshotDate)} />
                      {" "}{snapshotDate}
                    </label>
                  ))}
                </div>
              </div>
            )}
            {selectedDates.filter((snapshotDate) => !plannedDates.includes(snapshotDate)).length > 0 && (
              <div style={{ marginTop: "0.75rem", fontSize: "0.875rem", color: "#555" }}>
                {selectedDates.filter((snapshotDate) => !plannedDates.includes(snapshotDate)).map((snapshotDate) => (
                  <span key={snapshotDate} style={{ display: "inline-flex", alignItems: "center", gap: "0.25rem", marginRight: "0.75rem" }}>
                    Added: {snapshotDate}
                    <button type="button" aria-label={`Remove ${snapshotDate}`} onClick={() => toggleSelectedDate(snapshotDate)}>×</button>
                  </span>
                ))}
              </div>
            )}
            {canManageSnapshots && selectedDates.length > 0 && (
              <button disabled={busy} style={{ ...button, marginTop: "0.75rem" }} onClick={fetchSelectedDates}>
                Fetch selected dates ({selectedDates.length})
              </button>
            )}
          </div>

          <div style={card}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.75rem", flexWrap: "wrap" }}>
              <strong>Snapshots ({visibleSnapshots.length})</strong>
              <label>Show{" "}
                <select value={snapshotFilter} onChange={(e) => setSnapshotFilter(e.target.value)}>
                  <option value="all">all states</option>
                  <option value="active">active</option>
                  <option value="retired">retired</option>
                </select>
              </label>
            </div>
            {visibleSnapshots.length === 0 && <p>No snapshots match this filter.</p>}
            {visibleSnapshots.map((s) => (
              <div key={s.snapshot_id} style={{ borderTop: "1px solid #eee", padding: "0.75rem 0", display: "flex", justifyContent: "space-between", gap: "1rem", flexWrap: "wrap" }}>
                <div>
                  <strong>{s.snapshot_date}</strong> · {s.status} · {s.n_sections} sections · {Math.round(s.xml_bytes / 1024)} KB
                  {s.retired_reason && <div>Retired: {s.retired_reason}</div>}
                  <div>
                    <button type="button" style={{ ...button, marginTop: "0.4rem" }} onClick={() => setSnapshotDetails((current) => ({ ...current, [s.snapshot_id]: !current[s.snapshot_id] }))}>
                      {snapshotDetails[s.snapshot_id] ? "Hide details" : "Details"}
                    </button>
                  </div>
                  {snapshotDetails[s.snapshot_id] && (
                    <div style={{ marginTop: "0.5rem", fontSize: "0.8rem", color: "#555", overflowWrap: "anywhere" }}>
                      <div>ID: {s.snapshot_id}</div>
                      <div>Fetched: {s.fetched_at}</div>
                      <div>Up to date as of: {s.up_to_date_as_of || "not recorded"}</div>
                      <div>Source: <a href={s.source_url} target="_blank" rel="noreferrer">{s.source_url}</a></div>
                      <div>XML SHA-256: {s.xml_sha256}</div>
                    </div>
                  )}
                </div>
                <div style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
                  {canManageSnapshots && s.status === "active" ? (
                    <>
                      <input
                        aria-label={`Retirement reason for ${s.snapshot_id}`}
                        value={retireReasons[s.snapshot_id] || ""}
                        onChange={(e) => setRetireReasons((current) => ({ ...current, [s.snapshot_id]: e.target.value }))}
                        placeholder="Reason required to retire"
                      />
                      <button disabled={busy || !(retireReasons[s.snapshot_id] || "").trim()} style={button} onClick={() => {
                        if (window.confirm(`Retire snapshot ${s.snapshot_id}? Versions will be rebuilt from remaining active snapshots.`)) {
                          run("Retire", () => retireSnapshot(s.snapshot_id, retireReasons[s.snapshot_id]));
                        }
                      }}>Retire</button>
                    </>
                  ) : canManageSnapshots && s.status !== "active" ? (
                    <button disabled={busy} style={button} onClick={() => {
                      if (window.confirm(`Restore snapshot ${s.snapshot_id}?`)) {
                        run("Restore", () => restoreSnapshot(s.snapshot_id));
                      }
                    }}>Restore</button>
                  ) : null}
                </div>
              </div>
            ))}
          </div>

          <div style={card}>
            <strong>Recent snapshot operations</strong>
            {(overview?.runs || []).length === 0 && <p>No snapshot operations recorded.</p>}
            {(overview?.runs || []).map((r) => (
              <div key={r.run_id} style={{ borderTop: "1px solid #eee", padding: "0.6rem 0", fontSize: "0.875rem" }}>
                <strong>{r.kind}</strong> · {r.status} · {r.started_at}
                {r.finished_at && <> – {r.finished_at}</>}
                {r.detail && <div style={{ color: "#555" }}>{r.detail}</div>}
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
