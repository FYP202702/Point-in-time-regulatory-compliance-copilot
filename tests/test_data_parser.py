"""Rami: parsing eCFR XML into sections that follow the shared text format."""
from copilot_data.parser import parse_part_xml

XML = """<?xml version="1.0"?>
<DIV1 N="12" TYPE="TITLE"><HEAD>Title 12</HEAD>
<DIV3 N="X" TYPE="CHAPTER"><HEAD>CHAPTER X</HEAD>
<DIV5 N="1026" TYPE="PART"><HEAD>PART 1026—TRUTH IN LENDING (REGULATION Z)</HEAD>
 <DIV6 N="C" TYPE="SUBPART"><HEAD>Subpart C—Closed-End Credit</HEAD>
  <DIV8 N="§ 1026.18" TYPE="SECTION"><HEAD>§ 1026.18 Content of disclosures.</HEAD>
   <P>For each transaction, the creditor shall disclose the following information as applicable:</P>
   <P>(a) <I>Creditor.</I> The identity of the creditor making the disclosures.<SU>1</SU></P>
   <P>(b) <I>Amount financed.</I>   The amount financed,
      using that term.</P>
   <GPOTABLE><TTITLE>Example table</TTITLE><BOXHD><CHED>Term</CHED><CHED>Value</CHED></BOXHD>
     <ROW><ENT>APR</ENT><ENT>5%</ENT></ROW></GPOTABLE>
   <CITA>[76 FR 79822, Dec. 22, 2011, as amended at 81 FR 72389, Oct. 19, 2016]</CITA>
  </DIV8>
  <DIV8 N="1026.19" TYPE="SECTION"><HEAD>§ 1026.19 [Reserved]</HEAD></DIV8>
 </DIV6>
 <DIV9 N="Supplement I to Part 1026" TYPE="APPENDIX"><HEAD>Supplement I to Part 1026—Official Interpretations</HEAD>
  <P>Introduction text.</P>
  <HD SOURCE="HD1">Section 1026.18—Content of Disclosures</HD>
  <P>1. <I>Format.</I> Comment text about 1026.18.</P>
  <HD SOURCE="HD1">Section 1026.19—Reserved</HD>
  <P>2. Another comment.</P>
 </DIV9>
 <DIV9 N="Appendix A to Part 1026" TYPE="APPENDIX"><HEAD>Appendix A to Part 1026—Effect on State Laws</HEAD>
  <P>Single appendix body.</P>
 </DIV9>
</DIV5></DIV3></DIV1>""".encode("utf-8")


def parse():
    return {s.section_id: s for s in parse_part_xml(XML, 12, "X", "1026")}


def test_section_id_path_heading():
    s = parse()["1026.18"]
    assert s.heading == "§ 1026.18 Content of disclosures."
    assert s.path == ["Title 12", "Chapter X", "Part 1026", "Subpart C", "§ 1026.18"]
    assert s.subpart == "C" and s.kind == "section"


def test_one_paragraph_per_line_whitespace_and_footnotes():
    lines = parse()["1026.18"].text.split("\n")
    assert lines[1] == "(a) Creditor. The identity of the creditor making the disclosures."   # SU marker dropped
    assert lines[2] == "(b) Amount financed. The amount financed, using that term."           # whitespace collapsed
    assert "Example table" in lines and "Term | Value" in lines and "APR | 5%" in lines


def test_history_line_is_kept_apart_from_text():
    s = parse()["1026.18"]
    assert s.cita == ["76 FR 79822", "81 FR 72389"]
    assert "FR" not in s.text


def test_reserved_section_without_body_is_skipped():
    assert "1026.19" not in parse()


def test_supplement_split_at_hd1_headings():
    p = parse()
    assert "1026-Supplement-I-1026.18" in p and "1026-Supplement-I-1026.19" in p and "1026-Supplement-I-intro" in p
    u = p["1026-Supplement-I-1026.18"]
    assert u.kind == "appendix" and "Comment text about 1026.18." in u.text
    assert u.path[-2:] == ["Supplement I to Part 1026", "Section 1026.18—Content of Disclosures"]


def test_plain_appendix_is_one_unit():
    a = parse()["1026-Appendix-A"]
    assert a.text == "Single appendix body." and a.path[-1] == "Appendix A to Part 1026"


def test_hash_changes_with_text_and_differs_between_sections():
    a = parse_part_xml(XML, 12, "X", "1026")
    b = parse_part_xml(XML.replace(b"The amount financed", b"The total financed"), 12, "X", "1026")
    ha = {s.section_id: s.text_sha256 for s in a}
    hb = {s.section_id: s.text_sha256 for s in b}
    assert ha["1026.18"] != hb["1026.18"]
    assert ha["1026-Appendix-A"] == hb["1026-Appendix-A"]
    assert len(set(ha.values())) == len(ha)


def test_part_root_without_title_or_chapter_divs():
    xml = '<DIV5 N="1002" TYPE="PART"><DIV8 N="1002.1" TYPE="SECTION"><HEAD>§ 1002.1 Authority.</HEAD><P>(a) Text.</P></DIV8></DIV5>'.encode()
    [s] = parse_part_xml(xml, 12, "X", "1002")
    assert s.path == ["Title 12", "Chapter X", "Part 1002", "§ 1002.1"] and s.subpart is None
