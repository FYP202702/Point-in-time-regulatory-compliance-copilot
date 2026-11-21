"""The .env loader that replaces `set -a && . ./.env` (which does not work on Windows)."""
from copilot_shared.envfile import load_dotenv, parse_dotenv


def test_parse_handles_comments_quotes_export_and_bom():
    text = '﻿# comment\nA=1\nexport B="two words"\nC=\'x\'\nD=val # trailing\n\nbad line\nE=\n'
    assert parse_dotenv(text) == {"A": "1", "B": "two words", "C": "x", "D": "val", "E": ""}


def test_load_sets_missing_but_never_overrides(tmp_path, monkeypatch):
    f = tmp_path / ".env"
    f.write_text("COPILOT_X1=from_file\nCOPILOT_X2=from_file\n", encoding="utf-8")
    monkeypatch.delenv("COPILOT_X1", raising=False)
    monkeypatch.setenv("COPILOT_X2", "from_shell")
    assert load_dotenv(f) == ["COPILOT_X1"]
    import os
    assert os.environ["COPILOT_X1"] == "from_file" and os.environ["COPILOT_X2"] == "from_shell"
    monkeypatch.delenv("COPILOT_X1")


def test_missing_file_is_fine(tmp_path):
    assert load_dotenv(tmp_path / "nope.env") == []
