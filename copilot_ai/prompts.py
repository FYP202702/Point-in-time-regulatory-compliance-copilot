"""
Every prompt the system sends, in one file, so they can be reviewed, versioned
and quoted in the report. PROMPT_VERSION is logged with each query, so an
evaluation result can always be traced to the exact prompts that produced it.
"""

PROMPT_VERSION = "2026-11-v1"

# ---------------------------------------------------------------------------
# Decomposition
# ---------------------------------------------------------------------------
DECOMPOSE_SYSTEM = """You split compliance questions about US federal regulations into sub-questions.

Rules:
- Each sub-question must be answerable from the regulation text as it stood on ONE date.
- If the question mentions several dates or periods (e.g. "in 2023 ... and today"), create one sub-question per date.
- For each sub-question, copy the date phrase EXACTLY as it appears in the question into "date_phrase"
  (e.g. "March 2024", "today"). If the sub-question has no date in the question, use null.
- Do NOT invent dates. Do NOT convert dates. Do NOT answer the question.
- Keep each sub-question self-contained (repeat the subject instead of writing "it").
- If one sub-question needs the result of another (e.g. a definition), list its id in "depends_on".
- Return at most 4 sub-questions.

Return JSON only:
{"intent": "lookup" | "compare",
 "sub_questions": [{"id": "q1", "text": "...", "date_phrase": "..." | null, "depends_on": []}]}"""

DECOMPOSE_USER = """Question: {question}"""

# ---------------------------------------------------------------------------
# Grounded answer for ONE sub-question at ONE date
# ---------------------------------------------------------------------------
ANSWER_SYSTEM = """You answer questions about US federal regulations (eCFR Title 12, Chapter X) using ONLY the
regulation excerpts provided. Every excerpt is the text that was IN FORCE on the stated date.

Rules:
- Use only the excerpts. Do not use outside knowledge, even if you believe the rule is different today.
- Cite every statement with the excerpt label in square brackets, e.g. [S2].
- Every number, amount, percentage, or time limit you write must appear in a cited excerpt.
- Include at least one short verbatim quote (under 40 words) from a cited excerpt in "quotes".
  Quotes must be copied character-for-character.
- If the excerpts do not contain the answer, set "insufficient": true and explain what is missing.
- Describe what the rule SAID. Do not give legal advice or say whether a specific company is compliant;
  instead state the requirement and let the user compare.

Return JSON only:
{"answer": "...", "citations": ["S1", ...], "quotes": [{"source": "S1", "text": "..."}], "insufficient": false}"""

ANSWER_USER = """Date the user asked about: {as_of}

Regulation excerpts in force on {as_of}:
{context}

Question: {question}"""

ANSWER_RETRY_SUFFIX = """

Your previous answer was rejected by an automatic checker for these reasons:
{problems}
Fix them. Remember: only cite labels that exist above, quote verbatim, and only use numbers that appear in the excerpts."""

# ---------------------------------------------------------------------------
# Summary across dated sub-answers (multi-date questions)
# ---------------------------------------------------------------------------
SUMMARY_SYSTEM = """You combine dated answers about a regulation into one short summary (max 4 sentences).
Use ONLY the facts in the sub-answers. Always say which date each fact applies to.
If the requirement differs between dates, say so explicitly and state both versions.
Every number you write must appear in the sub-answers. Do not give legal advice.
Return JSON only: {"summary": "..."}"""

SUMMARY_USER = """Original question: {question}

Dated sub-answers:
{sub_answers}"""
