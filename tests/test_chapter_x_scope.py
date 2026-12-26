from copilot_data.config import DataSettings
from copilot_shared.contract import (
    CHAPTER_X_NAMED_PARTS,
    CHAPTER_X_PARTS,
    DEFAULT_PARTS,
)


def test_chapter_x_named_scope_is_the_default(monkeypatch):
    monkeypatch.delenv("COPILOT_PARTS", raising=False)
    assert CHAPTER_X_NAMED_PARTS == ("1002", "1005", "1024", "1026")
    assert CHAPTER_X_PARTS == CHAPTER_X_NAMED_PARTS
    assert DEFAULT_PARTS == CHAPTER_X_NAMED_PARTS
    assert DataSettings().parts == CHAPTER_X_NAMED_PARTS


def test_data_settings_can_override_chapter_x_scope(monkeypatch):
    monkeypatch.setenv("COPILOT_PARTS", "1026,1002")
    assert DataSettings().parts == ("1026", "1002")
