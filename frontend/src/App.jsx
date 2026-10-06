import React, { useState } from 'react';

export default function App() {
  const [question, setQuestion] = useState("");
  const [asOfDate, setAsOfDate] = useState("");
  const [answers, setAnswers] = useState([]);

  const handleSearch = async (e) => {
    e.preventDefault();
    
    // Calls the mocked FastAPI backend
    const response = await fetch('http://localhost:8000/api/v1/query', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        original_question: question,
        sub_questions: [
          { query: question, as_of_date: asOfDate }
        ]
      })
    });
    
    const data = await response.json();
    setAnswers(data);
  };

  return (
    <div style={{ padding: '2rem', maxWidth: '800px', margin: '0 auto', fontFamily: 'system-ui' }}>
      <h1>Compliance Copilot</h1>
      <p>Point-in-Time Regulatory Engine</p>
      
      <form onSubmit={handleSearch} style={{ display: 'flex', gap: '1rem', marginBottom: '2rem' }}>
        <input 
          type="text" 
          value={question} 
          onChange={(e) => setQuestion(e.target.value)} 
          placeholder="Was this practice compliant?"
          style={{ flexGrow: 1, padding: '0.5rem' }}
        />
        <input 
          type="date" 
          value={asOfDate} 
          onChange={(e) => setAsOfDate(e.target.value)} 
          style={{ padding: '0.5rem' }}
          required
        />
        <button type="submit" style={{ padding: '0.5rem 1rem', cursor: 'pointer' }}>Ask</button>
      </form>

      <div>
        {answers.map((ans, idx) => (
          <div key={idx} style={{ border: '1px solid #ccc', padding: '1rem', marginBottom: '1rem', borderRadius: '4px' }}>
            <p style={{ fontSize: '0.875rem', color: '#555', margin: '0 0 0.5rem 0' }}>
              <strong>Snapshot Date:</strong> {ans.snapshot_date} | <strong>Section:</strong> {ans.section_path}
            </p>
            <p style={{ margin: 0 }}>{ans.answer_text}</p>
          </div>
        ))}
      </div>
    </div>
  );
}