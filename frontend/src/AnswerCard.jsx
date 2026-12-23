import React, { useState } from "react";
import DiffPanel from "./DiffPanel";

const BADGE = {
  answered: { background: "#d1fae5", color: "#065f46" },
  abstained: { background: "#fef3c7", color: "#92400e" },
};

// ISO dates (YYYY-MM-DD) compare correctly as strings.
const clamp = (d, lo, hi) => (d < lo ? lo : d > hi ? hi : d);

export default function AnswerCard({ sub, coverage }) {
  const [showDiff, setShowDiff] = useState(false);
  const cite = sub.citations[0];
  // The diff reads Rami's database, whose date range can be narrower than the answer engine's.
  const diffMin = coverage.diff_start || coverage.start;
  const diffMax = coverage.diff_end || coverage.end;

  return (
    <div style={{ border: "1px solid #ccc", borderRadius: 6, padding: "1rem", marginBottom: "1rem" }}>
      <div style={{ display: "flex", justifyContent: "space-between", gap: "1rem" }}>
        <em>{sub.question}</em>
        <span style={{ ...BADGE[sub.status], padding: "0 0.5rem", borderRadius: 4, height: "1.5rem" }}>{sub.status}</span>
      </div>
      <p style={{ fontSize: "0.875rem", color: "#555" }}>
        <strong>As of:</strong> {sub.snapshot_date}
        {sub.section_path && <> | <strong>Section:</strong> {sub.section_path}</>}
        {cite && <> | <strong>In force:</strong> {cite.valid_from} → {cite.valid_to || "still in force"}</>}
      </p>
      <p style={{ margin: 0 }}>{sub.answer}</p>

      {sub.warnings.length > 0 && (
        <ul style={{ background: "#fffbeb", border: "1px solid #fde68a", borderRadius: 4, padding: "0.5rem 1.5rem", fontSize: "0.875rem" }}>
          {sub.warnings.map((w, i) => <li key={i}>{w}</li>)}
        </ul>
      )}

      {sub.citations.length > 0 && (
        <div style={{ marginTop: "0.75rem", fontSize: "0.875rem" }}>
          <strong>Sources</strong>
          {sub.citations.map((c, i) => (
            <div key={i} style={{ margin: "0.5rem 0" }}>
              {c.label && <strong>[{c.label}] </strong>}§ {c.section_id}: {c.heading}
              {c.quote && (
                <blockquote style={{ margin: "0.25rem 0 0 0", paddingLeft: "0.75rem", borderLeft: "3px solid #ddd", color: "#444" }}>
                  {c.quote}
                </blockquote>
              )}
            </div>
          ))}
        </div>
      )}

      {sub.status === "abstained" && sub.abstain_reason && (
        <p style={{ fontSize: "0.75rem", color: "#777", marginBottom: 0 }}>Reason code: {sub.abstain_reason}</p>
      )}

      {cite && !showDiff && (
        <button style={{ marginTop: "0.75rem" }} onClick={() => setShowDiff(true)}>What changed?</button>
      )}
      {cite && showDiff && (
        <DiffPanel
          sectionId={cite.section_id}
          defaultFrom={clamp(sub.snapshot_date, diffMin, diffMax)}
          defaultTo={diffMax}
          min={diffMin}
          max={diffMax}
          onClose={() => setShowDiff(false)}
        />
      )}
    </div>
  );
}