# copilot_ai/ - the Retrieval & AI layer

Takes a question and a date and returns a cited answer (or an honest "cannot answer"). Everything here reads Rami's export; nothing here writes to PostgreSQL.

| File | What it does |
| --- | --- |
| `pipeline.py` | The entry point. `CopilotPipeline.ask(question, date)` runs the whole path: split by date, check coverage, retrieve, generate, check, summarise, log. Tony's API calls this. |
| `temporal.py` | Finds dates in a question with rules (day, month, quarter, year, "today") and turns them into real calendar days. The AI never produces a date. |
| `decompose.py` | Splits a multi-date question into dated sub-questions. Gemini proposes, rules validate and can overrule. |
| `chunking.py` | Cuts each section version into chunks that never cross a section and follow paragraph labels (a), (1). |
| `index.py` | The SQLite index (`data/index.sqlite`): chunks, validity dates, embeddings. `pool_at(D)` is the date filter. Reuses embeddings of unchanged text. |
| `embeddings.py` | Turns text into vectors. Gemini through the OpenAI-compatible API (with retry and rate spacing), or an offline `hashing` fallback. |
| `bm25.py` | Hand-written keyword scorer, good at exact identifiers like "1026.18". |
| `retriever.py` | Ranks the date-filtered pool (embeddings + BM25 merged with RRF), pins named sections, follows cross-references, and guards against date leaks (`TemporalLeakError`). |
| `generate.py` | Builds the prompt from retrieved chunks and checks the model's answer: citations exist, quotes are verbatim, numbers are traced. One retry, then abstain. |
| `prompts.py` | All prompt texts, with a version number. |
| `llm.py` | The chat client (Gemini, OpenAI, Groq or Ollama through one OpenAI-compatible call). |
| `models.py` | Data classes (Chunk, Answer, SubAnswer...). Re-exports `SectionVersion` and `is_in_force` from `copilot_shared`. |
| `config.py` | Reads every setting from `.env` / environment variables. |
| `querylog.py` | Writes one analytics record per question (abstain reasons, timings). |
| `api_router.py` | Optional FastAPI router so Tony can mount the pipeline in the web app. |
