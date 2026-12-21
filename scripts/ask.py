r"""
Ask the copilot a question on the command line (after build_index.py):

    .\.venv\Scripts\python.exe scripts\ask.py "What is the late fee safe harbor for a credit card?" --date 2024-06-01
    .\.venv\Scripts\python.exe scripts\ask.py "What was the late fee safe harbor in 2023 and what is it now?"

--date is the date selector (the "as of" date). Without it, dates written in the question are used,
and if there are none, today.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from copilot_ai.config import Settings  # noqa: E402
from copilot_ai.embeddings import make_embedder  # noqa: E402
from copilot_ai.index import TemporalIndex  # noqa: E402
from copilot_ai.llm import make_chat_model  # noqa: E402
from copilot_ai.pipeline import CopilotPipeline  # noqa: E402
from copilot_ai.querylog import QueryLogger  # noqa: E402
from copilot_shared.envfile import load_dotenv  # noqa: E402


def main() -> None:
    load_dotenv()
    ap = argparse.ArgumentParser()
    ap.add_argument("question")
    ap.add_argument("--date", type=date.fromisoformat, help="as-of date, YYYY-MM-DD")
    ap.add_argument("--json", action="store_true", help="print the full answer object")
    args = ap.parse_args()
    s = Settings()
    index = TemporalIndex(s.index_path, make_embedder(s))
    pipe = CopilotPipeline(index, make_chat_model(s), s, QueryLogger(s.query_log_path))
    ans = pipe.ask(args.question, args.date)
    if args.json:
        print(json.dumps(ans.to_dict(), indent=2, default=str))
        return
    print(f"\nSTATUS: {ans.status}\n\n{ans.summary}\n")
    if ans.status == "error":
        # the pipeline hides the exception from users but writes it to the query log: show it here
        try:
            last = json.loads(Path(s.query_log_path).read_text(encoding="utf-8").strip().splitlines()[-1])
            print("ERROR DETAIL:", last.get("error"))
        except Exception as exc:  # noqa: BLE001
            print("Could not read the error from", s.query_log_path, "-", exc)
        print("(send this ERROR DETAIL line to Claude)\n")
    for sa in ans.sub_answers:
        print(f"--- as of {sa.snapshot_date} ({sa.status})")
        for c in sa.citations:
            print(f"    [{c.section_id}] {(c.quote or '')[:200]}")
        for w in sa.warnings:
            print(f"    ! {w}")
    print(f"\n{ans.disclaimer}")


if __name__ == "__main__":
    main()
