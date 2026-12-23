from datetime import date

from copilot_ai.temporal import clamp_to_coverage, find_dates, strip_date_phrases

TODAY = date(2026, 11, 5)


def one(text):
    ms = find_dates(text, TODAY)
    assert len(ms) == 1, ms
    return ms[0]


def test_day_formats():
    assert one("as of 2024-03-15?").start == date(2024, 3, 15)
    assert one("on March 15, 2024").start == date(2024, 3, 15)
    assert one("on 15 March 2024").start == date(2024, 3, 15)
    assert one("on 03/15/2024").start == date(2024, 3, 15)


def test_month_is_a_period_evaluated_at_its_start():
    m = one("Was this compliant in March 2024?")
    assert (m.start, m.end, m.granularity) == (date(2024, 3, 1), date(2024, 3, 31), "month")


def test_quarter_and_year():
    q = one("in Q2 2023")
    assert (q.start, q.end) == (date(2023, 4, 1), date(2023, 6, 30))
    y = one("during 2022")
    assert (y.start, y.end) == (date(2022, 1, 1), date(2022, 12, 31))


def test_relative_words_mean_today_once():
    ms = find_dates("Is it still allowed today?", TODAY)
    assert len(ms) == 1 and ms[0].start == TODAY


def test_section_numbers_and_amounts_are_not_years():
    assert find_dates("What does § 2010.5 say about a $2000 fee or 2020% rates?", TODAY) == []
    assert find_dates("What does 12 CFR 1026.18 require?", TODAY) == []


def test_two_dates_in_order():
    ms = find_dates("Compliant in 2023, and is it still compliant today?", TODAY)
    assert [m.start for m in ms] == [date(2023, 1, 1), TODAY]


def test_invalid_calendar_date_is_ignored():
    assert all(m.granularity != "day" for m in find_dates("on February 30, 2024", TODAY))


def test_strip_date_phrases():
    q = "What was the late fee cap in March 2024?"
    assert strip_date_phrases(q, find_dates(q, TODAY)) == "What was the late fee cap?"


def test_clamp_to_coverage():
    s, e = date(2020, 1, 1), date(2026, 9, 1)
    assert clamp_to_coverage(date(2019, 5, 1), s, e) == (date(2019, 5, 1), "before_coverage")
    assert clamp_to_coverage(date(2026, 11, 5), s, e) == (e, "after_coverage")
    assert clamp_to_coverage(date(2024, 1, 1), s, e) == (date(2024, 1, 1), None)
