const BASE = process.env.REACT_APP_API_URL || "http://localhost:8000";

async function call(path, options) {
  const res = await fetch(`${BASE}/api/v1${path}`, options);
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
