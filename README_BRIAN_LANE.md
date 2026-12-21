# Retrieval & AI layer (Brian's lane): status, results and handover

ESIB P2 · Point-in-Time Regulatory Compliance Copilot · state of 21 December 2026

Written for three readers. Everyone reads sections 1 to 5. Then:
**Rami** (data lane) reads section 6, **Tony** (app lane) reads section 7, **Mr. Georges Salloum** (supervisor) reads section 8.

---

## 1. In one minute

The copilot answers questions about four US CFPB regulations (12 CFR Parts 1002, 1005, 1024 and 1026) **as the law stood on a chosen date**. This lane takes Rami's export of every version of every section, builds a search index from it, and turns a question plus a date into a cited answer, or into an honest "I cannot answer".

The single rule everything rests on (defined once in `copilot_shared/contract.py`): a version of a section is in force on date D exactly when `valid_from <= D < valid_to` (`valid_to` empty means "still in force"). The index is **filtered by this rule before anything is ranked**, so text that was not in force on D can never reach the answer.

| Piece | State | How to see it |
| --- | --- | --- |
| Search index | Complete. 384 section versions cut into 31,022 chunks, each embedded with `gemini-embedding-2` (768 numbers per chunk). | `scripts\check_index.py` prints ALL CHECKS PASSED |
| Date-aware answers | Working. The same question gives **$30** as of 2024-03-01 and **$8** as of 2024-06-01 (credit card late fee, § 1026.52). | `scripts\ask.py` (section 2) |
| Honest abstention | Working. A date before our coverage (2021-01-01) abstains with `BEFORE_COVERAGE`; no answer is generated. | `scripts\brian_selfcheck.py` |
| Automatic tests | 98 passed, 2 skipped. The two skipped need a live PostgreSQL server or a live model. | `pytest -q` |
| Golden set | 50 questions, 16 of them date-sensitive, each signed against the eCFR text of its date. | `scripts\golden_offline.py validate eval\golden_set.jsonl` |
| Retrieval evaluation | Done, two runs (section 5). Date leakage **0.0**, the right section is in the top 6 for **100 %** of questions. | `eval\results\baseline.json`, `improved.json` |
| Answer-level evaluation (accuracy, abstention, citations, latency) | Run once on `gemini-3.1-flash-lite`: **30 of 37 answers correct (81 %)**, every citation valid, median latency 4.9 s. Weak spot: adversarial questions, 4 of 8 (section 5). | `eval\results\full-llm.json` |

## 2. Check it yourself (3 minutes, Windows PowerShell, from the project folder)

```powershell
.\.venv\Scripts\python.exe scripts\brian_selfcheck.py
```

It prints PASS / FAIL / WARN for about 35 checks, changes nothing, makes **no** API call and never prints the key. A healthy run ends with `ALL CHECKS PASSED`. Add `--live` to also run five small Gemini calls (chat, embedding, and the three questions below).

To ask one question by hand:

```powershell
.\.venv\Scripts\python.exe scripts\ask.py "What is the late fee safe harbor amount for a first late payment on a credit card?" --date 2024-03-01
.\.venv\Scripts\python.exe scripts\ask.py "What is the late fee safe harbor amount for a first late payment on a credit card?" --date 2024-06-01
.\.venv\Scripts\python.exe scripts\ask.py "What was the late fee safe harbor?" --date 2019-01-01
```

Expected: an answer with $30, an answer with $8, and an abstention (the date is before 2021-01-01).

## 3. The idea with one example

A normal "chat with the law" tool searches all text at once. Section 1026.52 exists in two versions: one says **$30**, the other **$8**. Mix them in one index and the tool can quote either, with no way to tell which applied on the day you care about. Here the question is first tied to a date, then only the text in force that day is searched.

```
Question: "late fee safe harbor?"  +  date 2024-03-01   ->  searches only text in force on 2024-03-01  ->  $30
Question: "late fee safe harbor?"  +  date 2024-06-01   ->  searches only text in force on 2024-06-01  ->  $8
```

## 4. How a question travels through the system

```
Rami's export (data\section_versions.jsonl + .meta.json)
        |  scripts\build_index.py  (or sync_index.py)
        v
data\index.sqlite   chunks + validity dates + embeddings + coverage dates
        |
        |  CopilotPipeline.ask(question, date)         copilot_ai\pipeline.py
        v
 1. dates         rules find the dates in the question ("March 15, 2024", "Q1 2024", "today"); the model never produces a date
 2. split         a multi-date question becomes at most 4 dated sub-questions (the model proposes, the rules validate)
 3. coverage      before 2021-01-01: abstain.  After 2026-09-01: use the latest snapshot and say so
 4. date filter   keep only chunks with valid_from <= D < valid_to
 5. retrieve      meaning search (embeddings) + keyword search (BM25), merged by rank (RRF), top 6, at most 2 chunks per section,
                  cross-references ("see § 1026.2(a)(17)") followed at the same date
 6. confidence    nothing relevant found: abstain
 7. generate      the model sees only the retrieved text and must quote it
 8. check         every citation exists, every quote is verbatim, every number appears in the cited text; one retry, then abstain
        v
Answer  (answer text, citations with their validity dates, warnings, abstain reason, disclaimer)
```

Abstention reasons: `BEFORE_COVERAGE`, `NO_VALID_TEXT`, `LOW_RETRIEVAL_CONFIDENCE`, `MODEL_INSUFFICIENT`, `GROUNDING_FAILED`, `LLM_ERROR`.

The Gemini model is used for exactly two things: proposing how to split a multi-date question, and writing the answer from text it was handed. It never decides a date and never decides which text was in force.

## 5. Evaluation results

**Golden set** (`eval\golden_set.jsonl`): 50 questions.

| Type | Count | What it tests |
| --- | --- | --- |
| date_sensitive | 16 | 7 question families asked at 2 or 3 different dates, with a different correct answer at each date |
| single | 10 | ordinary one-date questions |
| multi_hop | 6 | one question that needs two dates ("what was it in March 2023 and is it still the rule today?") |
| adversarial | 8 | questions worded with the old value, asked at a date when the new value applies |
| unanswerable | 10 | questions the corpus cannot answer; the correct behaviour is to abstain |

Each answerable question was signed (`verified_by`) only after a tool confirmed that the expected phrase appears literally in the eCFR text of that date.

**Two retrieval runs** (40 questions are scored for retrieval; the 10 unanswerable ones are not):

| Metric | Baseline (meaning search only, no cross-references) | Improved (meaning + keyword search, cross-references) |
| --- | --- | --- |
| hit@1 (right section ranked first) | 0.75 | 0.55 |
| recall@6 (right section in the top 6) | 1.0 | 1.0 |
| MRR (average of 1 / rank of the right section) | 0.875 | 0.7667 |
| **Temporal leakage, our retriever** | **0.0** | **0.0** |
| Temporal leakage, naive merged index (no date filter) | 0.6637 | 0.7024 |
| Multi-hop: dates split correctly | 1.0 | 1.0 |
| Multi-hop: right section found at each step | 1.0 | 1.0 |

Raw numbers: `eval\results\baseline.json` and `improved.json`. Both ran on the embedder `api:gemini-embedding-2:768`.

**What the numbers say**

1. **The date filter is what matters.** Without it, 66 % to 70 % of the retrieved chunks were not in force on the asked date. With it, none were (0.0 in both runs).
2. **The right section is always found.** Recall@6 is 1.0 in both runs, so the answer generator always receives the right section among its 6 chunks.
3. **Adding keyword search did not improve ranking on this set. It made hit@1 worse (0.75 to 0.55).** This is a negative result and we report it as it is. We looked at every case (`scripts\eval_misses.py`): in all 10 questions that got worse, the right section moved from rank 1 to rank 2. Nine times the section ahead of it was **Supplement I** (the official commentary), which repeats the rule in many words and so scores high on keywords. Once it was § 1026.35. Two questions got better.
4. Eight questions are ranked wrongly in both runs. Several have an expected section that is narrower than the text that wins (for example the same amount is also stated in § 1026.43). We did **not** edit the golden set to improve the numbers.

**Answer-level run** (`eval\results\full-llm.json`). All 50 questions went through the full pipeline: hybrid retrieval, the model proposes the date split and writes the answer, the checker validates it. The chat model was **`gemini-3.1-flash-lite`**, a lighter free model, because `gemini-3.6-flash` (the demo model) and `gemini-3.8-flash` were over quota or overloaded that day. It is **one run**, with no repeats, and it took about 70 minutes because the free tier throttled it.

| Metric | Result |
| --- | --- |
| Answer accuracy (every expected phrase appears in the answer) | **0.8108**, which is 30 of the 37 questions that expect an answer |
| ...by type | date_sensitive 0.9231 (12 of 13), single 0.90 (9 of 10), multi_hop 0.8333 (5 of 6), **adversarial 0.50 (4 of 8)** |
| Abstention accuracy (right decision: answer or refuse) | 0.90, which is 45 of 50 |
| Citation validity (every cited text was in force on the answer's date) | 1.0 |
| Latency, median / 95th percentile | 4.9 s / 74 s |

**Reading it**

1. **The 7 wrong answers:** `ds-qm-dti-2`, `single-07` (refused), `multihop-03`, `adv-02`, `adv-03` (refused, `GROUNDING_FAILED`), `adv-04`, `adv-08`. They have **not been analysed in detail yet**, so we do not know how many are model errors and how many are the strict phrase test.
2. **The 5 wrong decisions:** it refused when it should have answered (`single-07`, `adv-03`), and it answered when it should have refused (`unanswerable-05`, `ds-index-card-1`, `ds-index-heloc-1`). So it refused 10 of the 13 questions that should be refused, and answered 35 of the 37 that should be answered.
3. **Citation validity 1.0** matches the 0.0 leakage: no answer ever cited text that was not in force on its date.
4. **The 95th-percentile latency (74 s) is not typical.** It comes from free-tier throttling and retries; one question took 616 s. The median is 4.9 s. The figure times the answer call only: one question (`multihop-03`) also spent about 39 minutes outside that timer, most likely on a throttled call in the question-splitting step, so the real waiting that day was longer than the table says.
5. **Caveats.** A lighter model than the demo model, and one run. The model also splits the questions in this run, so retrieval differs a little from the retrieval-only runs (hit@1 0.525, MRR 0.7583); do not average the runs together.

## 6. For Rami (data lane)

**What this lane consumes.** Only the export, as defined in `claude/shared-contract.md` and `copilot_shared/contract.py`: `data\section_versions.jsonl` (one `SectionVersion` per line: `version_id`, `section_id`, `part`, `heading`, `path`, `text` with one paragraph per line, `valid_from`, `valid_to`, `fr_citations`) and `data\section_versions.meta.json` (coverage dates, parts, `n_versions`, licence). This lane never reads PostgreSQL directly. `copilot_shared/` and `sync_index.py` must stay identical in both lanes.

**Current match.** The index was built from the export of 2026-12-04: 384 versions, parts 1002 / 1005 / 1024 / 1026, coverage 2021-01-01 to 2026-09-01. `scripts\check_index.py` compares the index with the export chunk by chunk, so it will tell you if they ever drift apart.

**After every new export or rebuild**

| Where | Command | Notes |
| --- | --- | --- |
| A PC with the PostgreSQL database | `.\.venv\Scripts\python.exe scripts\sync_index.py` | re-embeds only what changed |
| A PC with only the export files | `.\.venv\Scripts\python.exe scripts\build_index.py` | adds new or changed versions, reuses embeddings of unchanged text; does not remove versions that disappeared |
| Any PC, clean start | `.\.venv\Scripts\python.exe scripts\build_index.py --rebuild` | deletes the index first; costs embedding quota |

Quota: the free Gemini tier allows about 1000 embedding requests per day per project and model (each text counts, the limit resets at midnight Pacific time). A run that hits the limit stops cleanly, keeps what it received, and the same command resumes later. Changing the embedder or its size makes the old index unusable (the code refuses to mix them), so keep `EMBEDDING_DIMENSIONS=768`.

**What the golden set depends on.** Expected phrases such as `$30`, `$8` or `$114,847` were checked against your section versions. If a re-export moves a `valid_from` or `valid_to`, run `.\.venv\Scripts\python.exe scripts\golden_offline.py validate eval\golden_set.jsonl` (it flags any question whose section is no longer in force on its date) and `scripts\brian_selfcheck.py`.

**Two data points worth a decision**

- **Supplement I (official commentary) is in the corpus** and often outranks the rule itself in keyword search (section 5, point 3). Keeping it is defensible, since it is part of the published regulation text in the eCFR. Decide with Mr. Salloum whether an answer from the commentary counts as correct.
- The data holds **no change to § 1026.52 after 2024-05-14** (see section 10).

## 7. For Tony (app lane)

**Mounting.** `copilot_ai\api_router.py` is a ready FastAPI router; auth and roles stay yours. It needs `fastapi` (commented out in `requirements.txt`). The pipeline is built the same way `scripts\ask.py` builds it:

```python
from fastapi import FastAPI
from copilot_ai.api_router import build_router
from copilot_ai.config import Settings
from copilot_ai.embeddings import make_embedder
from copilot_ai.index import TemporalIndex
from copilot_ai.llm import make_chat_model
from copilot_ai.pipeline import CopilotPipeline
from copilot_ai.querylog import QueryLogger
from copilot_shared.envfile import load_dotenv

load_dotenv()
s = Settings()
pipeline = CopilotPipeline(TemporalIndex(s.index_path, make_embedder(s)), make_chat_model(s), s, QueryLogger(s.query_log_path))
app = FastAPI()
app.include_router(build_router(pipeline), prefix="/api")
```

(The router import is the only part that needs `fastapi`; the construction lines are the ones `ask.py` runs. The router itself has not been run against a live FastAPI server in this lane, so test it once on your side.)

**Routes** (with `prefix="/api"`)

| Route | Body | Returns |
| --- | --- | --- |
| `POST /api/ask` | `{"question": "...", "as_of": "2024-03-01"}` (`as_of` optional: date written in the question, else today) | the Answer object below |
| `POST /api/retrieve` | `{"query": "...", "as_of": "2024-03-01", "k": 6}` | the chunks the retriever returns, no model call (admin / debug) |
| `GET /api/index/stats` | none | chunks, versions, sections, embedder, coverage dates |
| `GET /api/health` | none | `{"ok": true, ...}` or HTTP 503 if the index is empty |

**The Answer object** (trimmed; the full list of fields is the `Answer` dataclass in `copilot_ai\models.py`)

```json
{
  "query_id": "57e0a0c3245c",
  "question": "...",
  "selector_date": "2024-06-01",
  "status": "answered",
  "summary": "text to show, with [S1] markers",
  "sub_answers": [
    {
      "id": "q1",
      "as_of": "2024-06-01",
      "snapshot_date": "2024-06-01",
      "status": "answered",
      "answer": "...",
      "citations": [
        {"label": "S1", "section_id": "1026.52", "heading": "§ 1026.52 Limitations on fees.",
         "path": "Title 12 > Chapter X > Part 1026 > § 1026.52",
         "valid_from": "2024-05-14", "valid_to": null, "quote": "exact words from the regulation"}
      ],
      "abstain_reason": null,
      "warnings": []
    }
  ],
  "disclaimer": "This tool reports what the regulation text said on the selected date and quotes it. It is not legal advice.",
  "decomposition_method": "rules"
}
```

What the interface should do with it:

- `status` is `answered`, `partial` (some dates answered, some not) or `abstained`. For an abstention show `answer`, which already holds a plain-language reason, and keep `abstain_reason` for your admin analytics.
- A question with several dates returns several `sub_answers`, one per date. Show them in date order, each with its own `snapshot_date`.
- Show every entry of `warnings`. Examples: "Our latest snapshot is 2026-09-01; the answer uses the text in force on that date", and "§ 1026.52 changed on 2024-05-14, inside the period 'May 2024'".
- Answer text contains `[S1]`-style markers that point to the `citations` list. Show each citation's `valid_from` / `valid_to` and its `quote`.
- Always show `disclaimer`.
- `timings_ms` and `retrieved` are for the admin view. One query log line per question is written to `data\query_log.jsonl`.

**What the backend machine needs**

1. **The index file `data\index.sqlite`.** It is not in Git. It is roughly 100 MB or more (the vectors alone are about 95 MB: 31,022 chunks x 768 numbers x 4 bytes). Do **not** rebuild it yourself: the free embedding quota (about 1000 requests a day) makes a rebuild slow. Ask Rami or Brian for the file.
2. **Environment variables** (server settings, never committed). `LLM_API_KEY` is a secret.

| Variable | Value for the current index |
| --- | --- |
| `COPILOT_INDEX_PATH` | path to `index.sqlite` |
| `LLM_PROVIDER` | `gemini` |
| `LLM_API_KEY` | the Google AI Studio key |
| `LLM_MODEL` | `gemini-3.6-flash` |
| `EMBEDDER` | `openai-compatible` |
| `EMBEDDING_MODEL` | `gemini-embedding-2` |
| `EMBEDDING_DIMENSIONS` | `768` (must match the index, or startup stops with a clear message) |

3. **Concurrency.** The index can be read from several threads (checked from a second thread); it has not been load-tested.
4. **Latency.** Each question makes model calls over the internet, so expect seconds, not milliseconds. In the one answer-level run the median was 4.9 s and the 95th percentile 74 s; the slow tail came from free-tier throttling (section 5).

For the "what changed between two dates" feature you use Rami's `SectionDiff` / `PartDiff`, not this layer.

## 8. For Mr. Salloum (supervisor)

**Design decisions and why**

| Decision | Reason |
| --- | --- |
| Filter by date **before** ranking | Ranking first and filtering after can leave nothing, or let a wrong version in. Filtering first makes a date error impossible by construction, and the retriever also raises `TemporalLeakError` if it ever happened. |
| Dates are read by rules, never by the model | A date is the one thing that must not be invented. The model may point at a phrase; converting it to a day is deterministic and unit-tested. "March 2024" is read as a period evaluated at its start, and the answer warns if a cited section changed inside the period. |
| Chunks never cross a section and follow the regulation's own paragraphs (a), (1) | Each chunk then has exactly one validity interval, and citations stay at the level lawyers cite. |
| Meaning search and keyword search together | Questions mix identifiers ("§ 1026.18") and paraphrases. Section 5 shows that on our golden set the combination did **not** beat meaning search alone at ranking the right section first. |
| Answers must be quoted and checked | Every citation must exist, every quote must be a verbatim span of the cited text, every number must appear in the cited text. One retry, then abstain. This addresses numbers that cannot be traced to a source. |
| Abstain rather than guess | Six explicit abstention reasons, counted in the query log. |
| Provider independence | Chat and embeddings go through the OpenAI-compatible interface; `LLM_PROVIDER` switches between Gemini, OpenAI, Groq and a local Ollama without code changes. Gemini's free tier is used. |

**Evaluation design.** A golden set of 50 questions (16 date-sensitive in 7 families) signed against the eCFR text of each date; the same questions run against our retriever and against a naive merged index to measure date leakage; per-type recall; multi-hop checks on dates and steps. Results and an honest negative finding are in section 5.

**Points on which your guidance would help**

1. How many golden questions, and which mix, you expect (we have 50 with 16 date-sensitive).
2. Whether an answer taken from Supplement I (official commentary) counts as correct when the question targets the rule itself.
3. Whether the written report should present the retrieval-mode comparison as the "deliberate improvement" experiment with its negative result, or whether another before/after pair is expected.

**Use of AI.** Gemini is a runtime component, as described in section 4. AI assistance in writing the code and documents is to be recorded in the team's AI log (`AI_LOG`).

## 9. Reproduce everything

```powershell
# the self-check (no API call)
.\.venv\Scripts\python.exe scripts\brian_selfcheck.py

# the tests (offline)
.\.venv\Scripts\python.exe -m pytest -q

# the two retrieval runs (a few dozen embedding requests, one per question)
.\.venv\Scripts\python.exe eval\harness.py --golden eval\golden_set.jsonl --label baseline --mode dense --no-xrefs
.\.venv\Scripts\python.exe eval\harness.py --golden eval\golden_set.jsonl --label improved --mode hybrid
.\.venv\Scripts\python.exe eval\harness.py --compare eval\results\baseline.json eval\results\improved.json

# which questions got worse or better, and why (no API call)
.\.venv\Scripts\python.exe scripts\eval_misses.py

# the answer-level run (done once on gemini-3.1-flash-lite; about 70 minutes when the free tier throttles; it stops by itself if Gemini keeps failing)
$env:LLM_MODEL="gemini-3.1-flash-lite"
.\.venv\Scripts\python.exe eval\harness.py --golden eval\golden_set.jsonl --label full-llm --mode hybrid --with-llm --pause 5
```

## 10. Known limits

- **Coverage.** Four parts (1002, 1005, 1024, 1026), 2021-01-01 to 2026-09-01. Nothing else: no state law, no other titles.
- **The text is the eCFR text.** Events that do not change the eCFR text are not reflected. Example: the CFPB late-fee rule ($8 safe harbor, effective date 2024-05-14) was challenged in court, its implementation was stayed, and on 2025-04-15 a federal court in Texas vacated it by consent judgment (checked on 2026-12-22 against law-firm summaries and the ABA Banking Journal). Our data shows no change to § 1026.52 after 2024-05-14, so a question about late fees dated after April 2025 would still return the 2024 text. The golden set and the demo therefore ask late-fee questions about earlier dates, and the `$8` shown for 2024-06-01 is what the published text said that day, not what banks were able to charge in practice.
- **Ranking.** The right section is always in the top 6 but not always first (hit@1 0.55 to 0.75); the commentary sometimes outranks the rule. A possible fix is to list the rule before its commentary when both are retrieved. Not done.
- **Generated answers were scored once, on a lighter model:** 30 of 37 correct, adversarial questions 4 of 8, and the misses are not analysed yet (section 5).
- **Free-tier limits.** Embedding quota (about 1000 requests a day) and temporary "model busy" errors (HTTP 503) happen. The pipeline returns `LLM_ERROR` and the same question works a minute later.
- **Not legal advice.** The disclaimer is part of every answer.

## 11. Where the code is

`copilot_ai\README.md` lists every file of this lane. Scripts: `build_index.py`, `sync_index.py`, `check_index.py`, `index_status.py`, `gemini_check.py`, `ask.py`, `golden_offline.py`, `eval_misses.py`, `brian_selfcheck.py`. Evaluation: `eval\harness.py`, `eval\golden_set.jsonl`, `eval\results\`. The explanation document "How the Retrieval & AI Layer Works" gives the step-by-step version.

Never committed to Git: `.env` (the API key), `data\` (the export and the index), `.venv\`.
