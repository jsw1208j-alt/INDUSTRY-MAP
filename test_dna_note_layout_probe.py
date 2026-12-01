import unittest
from tools.dna_note_layout_probe import analyze

class LayoutProbeTest(unittest.TestCase):
    def test_nonstandard_heading_preserved(self):
        raw="""<DOCUMENT><BODY><P>연결재무제표 주석</P><P>30. 현금흐름에 관한 사항</P>
        <P>(단위: 천원)</P><TABLE><TR><TD>구분</TD><TD>당분기</TD><TD>전분기</TD></TR>
        <TR><TD>감가상각비</TD><TD>100</TD><TD>80</TD></TR></TABLE></BODY></DOCUMENT>""".encode()
        a=analyze(raw)
        self.assertEqual(a["related_table_count"],1)
        self.assertEqual(a["tables"][0]["heading"],"30. 현금흐름에 관한 사항")
        self.assertEqual(a["tables"][0]["column_counts"],[3])
        self.assertFalse(a["cash_headings"][0]["exact_heading"])
    def test_diagnostic_never_approves(self):
        raw="<DOCUMENT><P>25. 현금흐름표 (연결)</P><TABLE><TR><TD>감가상각비</TD><TD>10</TD></TR></TABLE></DOCUMENT>".encode()
        a=analyze(raw)
        self.assertNotIn("candidate",a)
        self.assertNotIn("ttm_won",a)
