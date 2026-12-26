import React, { useEffect, useState } from "react";
import { askQuestion, getCoverage } from "./api";
import AnswerCard from "./AnswerCard";
import AdminPanel from "./AdminPanel";

export default function App() {
  const [view, setView] = useState("ask");
  const [coverage, setCoverage] = useState(null);
  const [question, setQuestion] = useState("");
  const [asOf, setAsOf] = useState("");
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    getCoverage()
      .then((c) => { setCoverage(c); setAsOf(c.end); })
      .catch((e) => setError(e.message));
  }, []);

  const submit = async (e) => {
    e.preventDefault();
    setLoading(true); setError(""); setResult(null);
    try { setResult(await askQuestion(question, asOf)); }
    catch (err) { setError(err.message); }
    finally { setLoading(false); }
  };

  return (
    <div style={{ padding: "2rem", maxWidth: 820, margin: "0 auto", fontFamily: "system-ui" }}>
      <h1>Compliance Copilot</h1>
      <nav style={{ display: "flex", gap: "0.5rem", marginBottom: "1.5rem" }}>
        <button type="button" style={{ padding: "0.4rem 0.75rem", fontWeight: view === "ask" ? "bold" : "normal" }} onClick={() => setView("ask")}>
          Ask
        </button>
        <button type="button" style={{ padding: "0.4rem 0.75rem", fontWeight: view === "admin" ? "bold" : "normal" }} onClick={() => setView("admin")}>
          Administration
        </button>
      </nav>

      {view === "admin" ? <AdminPanel /> : (
        <>
      <p>Ask what the rule said on a given date. Pick the date the practice happened, not today's date.</p>

      <form onSubmit={submit} style={{ display: "flex", gap: "1rem", marginBottom: "1rem", flexWrap: "wrap" }}>
        <input
          type="text" value={question} onChange={(e) => setQuestion(e.target.value)}
          placeholder="Was this practice compliant?" required minLength={3}
          style={{ flexGrow: 1, padding: "0.5rem", minWidth: 240 }}
        />
        <label>
          As of{" "}
          <input
            type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} required
            min={coverage?.start} max={new Date().toISOString().slice(0, 10)}
            style={{ padding: "0.5rem" }}
          />
        </label>
        <button type="submit" disabled={loading || !coverage} style={{ padding: "0.5rem 1rem" }}>
          {loading ? "Asking… (can take a few seconds)" : "Ask"}
        </button>
      </form>

      {coverage && (
        <p style={{ fontSize: "0.8rem", color: "#666" }}>
          Data covers {coverage.start} to {coverage.end} (Part {coverage.parts.join(", ")}).
        </p>
      )}
      {error && <p style={{ color: "#b91c1c" }}>{error}</p>}

      {result && (
        <>
          {result.status === "error" && <p style={{ color: "#b91c1c" }}>{result.summary}</p>}
          {result.sub_answers.length > 1 && (
            <div style={{ background: "#f3f4f6", borderRadius: 6, padding: "1rem", marginBottom: "1rem", whiteSpace: "pre-wrap" }}>
              <strong>Summary</strong>
              <p style={{ margin: "0.5rem 0 0 0" }}>{result.summary}</p>
            </div>
          )}
          {result.sub_answers.map((s, i) => <AnswerCard key={i} sub={s} coverage={coverage} />)}
          <p style={{ fontSize: "0.8rem", color: "#666" }}>{result.disclaimer}</p>
        </>
      )}
        </>
      )}
    </div>
  );
}