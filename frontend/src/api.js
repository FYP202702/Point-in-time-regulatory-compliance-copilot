const BASE = process.env.REACT_APP_API_URL || "http://localhost:8000";

async function call(path, options) {
  const token = localStorage.getItem("copilot_auth_token");
  const headers = new Headers(options?.headers || {});
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const withAuth = options ? { ...options, headers } : { headers };
  const res = await fetch(`${BASE}/api/v1${path}`, withAuth);
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try { detail = (await res.json()).detail || detail; } catch (_) { /* keep default */ }
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return res.json();
}

export const getCoverage = () => call("/coverage");
export const askQuestion = (question, asOf) =>
  call("/ask", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question, as_of: asOf || null }),
  });
export const getDiff = (sectionId, a, b) =>
  call(`/diff?section_id=${encodeURIComponent(sectionId)}&date_a=${a}&date_b=${b}`);

export const getAdminOverview = () => call("/admin/overview");
export const getAdminSnapshots = (part, activeOnly = false) => {
  const params = new URLSearchParams();
  if (part) params.set("part", part);
  if (activeOnly) params.set("active_only", "true");
  return call(`/admin/snapshots${params.size ? `?${params.toString()}` : ""}`);
};
export const getAdminSections = (part) =>
  call(`/admin/sections?part=${encodeURIComponent(part)}`);
export const refreshAmendmentDates = (part) =>
  call("/admin/snapshots/amendment-dates", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ part }),
  });
export const fetchFederalRegister = (part) =>
  call("/admin/snapshots/federal-register", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ part }),
  });
export const planSnapshots = (part, start, end, maxDates = 12) =>
  call("/admin/snapshots/plan", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ part, start, end, max_dates: maxDates }),
  });
export const fetchSnapshots = (part, dates) =>
  call("/admin/snapshots/fetch", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ part, dates }),
  });
export const fetchPlannedSnapshots = (part, start, end, maxDates = 12) =>
  call("/admin/snapshots/fetch-planned", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ part, start, end, max_dates: maxDates }),
  });
export const rebuildSnapshots = (part) =>
  call("/admin/snapshots/rebuild", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ part }),
  });
export const retireSnapshot = (snapshotId, reason) =>
  call("/admin/snapshots/retire", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ snapshot_id: snapshotId, reason }),
  });
export const restoreSnapshot = (snapshotId) =>
  call("/admin/snapshots/restore", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ snapshot_id: snapshotId }),
  });
export const getAdminWatches = () => call("/admin/watches");
export const addAdminWatch = (sectionId, label, createdBy, emailRecipients = []) =>
  call("/admin/watches", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      section_id: sectionId,
      label: label || null,
      created_by: createdBy || null,
      email_recipients: emailRecipients,
    }),
  });
export const removeAdminWatch = (watchId) =>
  call("/admin/watches/remove", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ watch_id: watchId }),
  });
export const getAdminAlerts = (unseen = false) =>
  call(`/admin/alerts${unseen ? "?unseen=true" : ""}`);
export const markAdminAlertSeen = (alertId) =>
  call("/admin/alerts/seen", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ alert_id: alertId }),
  });
export const getAlertDeliveryStatus = () => call("/admin/alerts/delivery-status");
export const deliverAdminAlerts = (alertId = null) =>
  call("/admin/alerts/deliver", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ alert_id: alertId }),
  });
export const retryAdminAlertDelivery = (deliveryId) =>
  call("/admin/alerts/delivery-retry", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ delivery_id: deliveryId }),
  });

export const getAuthStatus = () => call("/auth/status");
export const login = (username, password) =>
  call("/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
export const getAuthMe = () => call("/auth/me");
export const getAdminUsers = () => call("/admin/users");
export const upsertAdminUser = (username, password, role, active) =>
  call("/admin/users", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password: password || null, role, active }),
  });
