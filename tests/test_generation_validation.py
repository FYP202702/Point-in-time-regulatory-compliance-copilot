"""The checker must reject the ways a model typically goes wrong."""
from datetime import date

from copilot_ai.generate import build_context, generate_answer, validate
from copilot_ai.llm import ScriptedChat
from copilot_ai.retriever import TemporalRetriever

AS_OF = date(2025, 6, 1)


def _labels(index, settings):
    res = TemporalRetriever(index, settings).retrieve("late payment fee limit", AS_OF)
    _, labels = build_context(res.chunks, AS_OF)
    return res, labels


def _s1_quote(labels):
    return "exceeds $30 for any single late payment" if "$30" in labels["S1"].chunk.text else labels["S1"].chunk.text.split("\n")[1][:60]


def test_good_answer_passes(index, settings):
    _, labels = _labels(index, settings)
    q = _s1_quote(labels)
    raw = {"answer": "The fee may not exceed $30 [S1].", "citations": ["S1"], "quotes": [{"source": "S1", "text": q}]}
    assert validate(raw, labels, AS_OF) == []


def test_invented_label_rejected(index, settings):
    _, labels = _labels(index, settings)
    raw = {"answer": "See [S9].", "citations": ["S9"], "quotes": [{"source": "S1", "text": _s1_quote(labels)}]}
    assert any("not provided" in p for p in validate(raw, labels, AS_OF))


def test_paraphrased_quote_rejected(index, settings):
    _, labels = _labels(index, settings)
    raw = {"answer": "Max $30 [S1].", "citations": ["S1"], "quotes": [{"source": "S1", "text": "late fees are capped at thirty dollars"}]}
    assert any("not verbatim" in p for p in validate(raw, labels, AS_OF))


def test_number_from_outside_knowledge_rejected(index, settings):
    """The classic failure: the model 'knows' the old $25 limit and writes it. It is not in the 2025 excerpts."""
    _, labels = _labels(index, settings)
    raw = {"answer": "The fee may not exceed $25 [S1].", "citations": ["S1"], "quotes": [{"source": "S1", "text": _s1_quote(labels)}]}
    assert any("numbers not found" in p and "25" in p for p in validate(raw, labels, AS_OF))


def test_retry_then_abstain(index, settings):
    res, labels = _labels(index, settings)
    bad = {"answer": "It is $99 [S1].", "citations": ["S1"], "quotes": [{"source": "S1", "text": _s1_quote(labels)}]}
    llm = ScriptedChat(lambda s, u: bad)
    out = generate_answer("late fee?", res, llm, retries=1)
    assert out.status == "abstained" and out.abstain_reason == "GROUNDING_FAILED"
    assert len(llm.calls) == 2 and "rejected by an automatic checker" in llm.calls[1][1]


def test_insufficient_is_an_honest_abstention(index, settings):
    res, _ = _labels(index, settings)
    llm = ScriptedChat(lambda s, u: {"answer": "The excerpts do not cover interest rates.", "insufficient": True})
    out = generate_answer("What is the maximum interest rate?", res, llm)
    assert out.status == "abstained" and out.abstain_reason == "MODEL_INSUFFICIENT"
