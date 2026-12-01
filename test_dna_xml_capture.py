import unittest
from tools.dna_xml_capture import inspect, sha, clean
class XmlCaptureTest(unittest.TestCase):
    def test_unrecognized_heading_and_nested_table(self):
        raw='''<DOCUMENT><BODY><P>3. 연결재무제표 주석</P><P>10. 유형자산 및 리스</P>
        <TABLE><TR><TD>당기</TD><TD>(단위 : 원)</TD></TR></TABLE>
        <TABLE><TR><TD><P>자산 변동표</P><TABLE><TR><TD ROWSPAN="2">감가상각비</TD><TD>123</TD></TR><TR><TD>456</TD></TR></TABLE></TD></TR></TABLE>
        </BODY></DOCUMENT>'''.encode()
        a=inspect(raw,"CFS")
        self.assertEqual(a["strict_status"],"OK")
        self.assertEqual(len(a["tables"]),1)
        t=a["tables"][0]
        self.assertEqual(t["heading"],"10. 유형자산 및 리스")
        self.assertEqual(t["rows"][0][0]["rowspan"],"2")
        self.assertEqual(t["context"][-1]["rows"],[["당기","(단위 : 원)"]])
        self.assertEqual(t["fragment_sha256"],sha(t["xml"].encode()))
    def test_unsafe_entities(self):
        from tools.dart_xbrl_notes import NoteError
        with self.assertRaises(NoteError):
            clean(b'<!DOCTYPE DOCUMENT [<!ENTITY x SYSTEM "file:///etc/passwd">]><DOCUMENT/>')
