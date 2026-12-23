from datetime import date

from copilot_ai.chunking import chunk_section, ntokens
from copilot_ai.models import SectionVersion


def _sv(text):
    return SectionVersion("1.1@2020-01-01", "1.1", "1", "§ 1.1 Test.", ["Title 12", "Part 1", "§ 1.1"], text,
                          date(2020, 1, 1), date(2022, 1, 1))


def test_short_section_is_one_chunk_with_heading_and_interval():
    cs = chunk_section(_sv("(a) Short rule."), max_tokens=50)
    assert len(cs) == 1
    assert cs[0].text.startswith("§ 1.1 Test.")
    assert (cs[0].valid_from, cs[0].valid_to) == (date(2020, 1, 1), date(2022, 1, 1))


def test_long_section_splits_on_paragraph_labels():
    text = "\n".join(f"({c}) " + " ".join(["word"] * 60) for c in "abc")
    cs = chunk_section(_sv(text), max_tokens=80, min_tokens=10)
    assert [c.paragraph_label for c in cs] == ["(a)", "(b)", "(c)"]
    assert all(ntokens(c.text) <= 80 + 6 for c in cs)  # + heading words


def test_roman_i_is_not_mistaken_for_paragraph_i():
    text = "(a) Intro " + " ".join(["w"] * 60) + "\n(i) roman sub item " + " ".join(["w"] * 60) + "\n(b) Next " + " ".join(["w"] * 60)
    cs = chunk_section(_sv(text), max_tokens=150, min_tokens=10)
    assert [c.paragraph_label for c in cs] == ["(a)", "(b)"]
    assert "(i) roman" in cs[0].text


def test_numbered_subparagraphs_keep_parent_lead_in():
    lead = "(a) Content. The creditor shall disclose the following:"
    items = "\n".join(f"({n}) item {n} " + " ".join(["x"] * 50) for n in range(1, 4))
    cs = chunk_section(_sv(lead + "\n" + items), max_tokens=80, min_tokens=10)
    assert [c.paragraph_label for c in cs] == ["(a)(1)", "(a)(2)", "(a)(3)"]
    assert all("The creditor shall disclose" in c.text for c in cs)
