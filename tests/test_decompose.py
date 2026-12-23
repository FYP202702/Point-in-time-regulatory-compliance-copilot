from datetime import date

from copilot_ai.decompose import decompose_llm, decompose_rules
from copilot_ai.llm import LLMError, ScriptedChat

TODAY = date(2026, 11, 5)
SEL = date(2026, 9, 1)


def test_no_date_uses_selector():
    dq = decompose_rules("What is the late fee limit?", SEL, TODAY)
    assert [(s.as_of, s.date_source) for s in dq.sub_questions] == [(SEL, "selector")]


def test_date_in_question_overrides_selector():
    dq = decompose_rules("What was the late fee limit in March 2024?", SEL, TODAY)
    assert dq.sub_questions[0].as_of == date(2024, 3, 1)
    assert dq.sub_questions[0].period_end == date(2024, 3, 31)
    assert dq.notes


def test_two_dates_become_two_subquestions():
    dq = decompose_rules("Was a $30 late fee allowed in 2022, and is it still allowed today?", SEL, TODAY)
    assert [s.as_of for s in dq.sub_questions] == [date(2022, 1, 1), TODAY]
    assert dq.intent == "compare"


def test_compare_wording_with_one_date_adds_selector():
    dq = decompose_rules("Has the coverage threshold changed since 2021?", SEL, TODAY)
    assert [s.as_of for s in dq.sub_questions] == [date(2021, 1, 1), SEL]


def test_llm_hallucinated_date_is_rejected():
    llm = ScriptedChat(lambda s, u: {"sub_questions": [
        {"id": "q1", "text": "late fee limit", "date_phrase": "June 2019"}]})
    dq = decompose_llm("What was the late fee limit in March 2024?", SEL, llm, TODAY)
    assert dq.method == "rules"
    assert dq.sub_questions[0].as_of == date(2024, 3, 1)
    assert any("hallucinated" in n for n in dq.notes)


def test_llm_dropping_a_date_is_rejected():
    llm = ScriptedChat(lambda s, u: {"sub_questions": [
        {"id": "q1", "text": "late fee limit", "date_phrase": "2022"}]})
    dq = decompose_llm("Late fee limit in 2022 and today?", SEL, llm, TODAY)
    assert dq.method == "rules" and len(dq.sub_questions) == 2


def test_good_llm_split_is_accepted():
    llm = ScriptedChat(lambda s, u: {"intent": "lookup", "sub_questions": [
        {"id": "q1", "text": "What was the late fee limit?", "date_phrase": "2022"},
        {"id": "q2", "text": "What was the coverage threshold?", "date_phrase": "2025"}]})
    dq = decompose_llm("What was the late fee limit in 2022 and the coverage threshold in 2025?", SEL, llm, TODAY)
    assert dq.method == "llm"
    assert [(s.text, s.as_of) for s in dq.sub_questions] == [
        ("What was the late fee limit?", date(2022, 1, 1)),
        ("What was the coverage threshold?", date(2025, 1, 1)),
    ]
    assert dq.intent == "compare"


def test_llm_failure_falls_back_to_rules():
    def boom(s, u):
        raise LLMError("rate limited")
    dq = decompose_llm("Late fee limit in 2022?", SEL, ScriptedChat(boom), TODAY)
    assert dq.method == "rules" and dq.sub_questions[0].as_of == date(2022, 1, 1)
