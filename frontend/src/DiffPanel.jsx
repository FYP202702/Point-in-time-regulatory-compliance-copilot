import React, { useEffect, useState } from "react";
import { getDiff } from "./api";

const styles = {
  insert: { background: "#d1fae5", textDecoration: "none" },
  delete: { background: "#fee2e2", textDecoration: "line-through" },
};

export default function DiffPanel({ sectionId, defaultFrom, defaultTo, min, max, onClose }) {
  const [dateA, setDateA] = useState(defaultFrom);
  const [dateB, setDateB] = useState(defaultTo);
  const [diff, setDiff] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    setError("");
    getDiff(sectionId, dateA, dateB).then(setDiff).catch((e) => { setDiff(null); setError(e.message); });
  }, [sectionId, dateA, dateB]);

  return (
    <div style={{ borderTop: "1px solid #ddd", marginTop: "1rem", paddingTop: "1rem" }}>
      <div style={{ display: "flex", gap: "0.75rem", alignItems: "center", flexWrap: "wrap" }}>
        <strong>What changed in § {sectionId}</strong>
        <label>from <input type="date" value={dateA} min={min} max={max} onChange={(e) => setDateA(e.target.value)} /></label>
        <label>to <input type="date" value={dateB} min={min} max={max} onChange={(e) => setDateB(e.target.value)} /></label>
        <button onClick={onClose}>Close</button>
      </div>
      {error && <p style={{ color: "#b91c1c" }}>{error}</p>}
      {diff && (
        <>
          <p style={{ fontSize: "0.875rem", color: "#555" }}>
            Status: <strong>{diff.status}</strong> · +{diff.words_added} / −{diff.words_removed} words
          </p>
          {diff.status === "unchanged" && <p>The section text is identical on both dates.</p>}
          {diff.status !== "unchanged" && diff.status !== "absent" && (
            <p style={{ whiteSpace: "pre-wrap", lineHeight: 1.6 }}>
              {diff.ops.map((op, i) => <span key={i} style={styles[op.op]}>{op.text}</span>)}
            </p>
          )}
          {diff.status === "absent" && <p>The section does not exist on either date.</p>}
          {diff.amendments.length > 0 && (
            <div>
              <strong>Amendments in this period</strong>
              <ul>
                {diff.amendments.map((a) => (
                  <li key={a.document_number}>
                    {a.citation} — {a.title} (effective {a.effective_on})
                    {a.html_url && <> · <a href={a.html_url} target="_blank" rel="noreferrer">Federal Register</a></>}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </>
      )}
    </div>
  );
}
