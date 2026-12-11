import React, { useState } from "react";
import DiffPanel from "./DiffPanel";

const BADGE = {
  answered: { background: "#d1fae5", color: "#065f46" },
  abstained: { background: "#fef3c7", color: "#92400e" },
};

export default function AnswerCard({ sub, coverage }) {
  const [showDiff, setShowDiff] = useState(false);
  const cite = sub.citations[0];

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
      {cite && !showDiff && (
        <button style={{ marginTop: "0.75rem" }} onClick={() => setShowDiff(true)}>What changed?</button>
      )}
      {cite && showDiff && (
        <DiffPanel
          sectionId={cite.section_id}
          defaultFrom={sub.snapshot_date}
          defaultTo={coverage.end}
          min={coverage.start}
          max={coverage.end}
          onClose={() => setShowDiff(false)}
        />
      )}
    </div>
  );
}
