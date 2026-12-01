"""Synthetic XBRL fixtures; real filings are separately probed."""
import io
import unittest
import zipfile
from tools.dart_xbrl_notes import extract_dna, recover_ttm, receipt_from_rows

IFRS = "http://xbrl.ifrs.org/taxonomy/2025-03-27/ifrs-full"
RECEIPT = "20261116001915"
CFO = "CashFlowsFromUsedInOperatingActivities"
TOTAL = "AdjustmentsForDepreciationAndAmortisationExpense"
DEP = "AdjustmentsForDepreciationExpense"
AMORT = "AdjustmentsForAmortisationExpense"


def ctx(cid="c", scope="ConsolidatedMember", start="2026-01-01", end="2026-09-30",
        entity="ABC", extra="", axis=True):
    dim = f'<d:explicitMember dimension="i:ConsolidatedAndSeparateFinancialStatementsAxis">i:{scope}</d:explicitMember>' if axis else ""
    return f'<x:context id="{cid}"><x:entity><x:identifier scheme="urn:issuer">{entity}</x:identifier></x:entity><x:period><x:startDate>{start}</x:startDate><x:endDate>{end}</x:endDate></x:period><x:scenario>{dim}{extra}</x:scenario></x:context>'


def fact(concept, n, cid="c", unit="krw", prefix="i"):
    return f'<{prefix}:{concept} contextRef="{cid}" unitRef="{unit}" decimals="-3">{n}</{prefix}:{concept}>'


def instance(contexts, facts):
    return f'<x:xbrl xmlns:x="http://www.xbrl.org/2003/instance" xmlns:d="http://xbrl.org/2006/xbrldi" xmlns:i="{IFRS}" xmlns:iso="http://www.xbrl.org/2003/iso4217" xmlns:e="urn:issuer:extension"><x:unit id="krw"><x:measure>iso:KRW</x:measure></x:unit><x:unit id="usd"><x:measure>iso:USD</x:measure></x:unit>{contexts}{facts}</x:xbrl>'


def archive(xml, extras=None):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("instance.xbrl", xml)
        for name, content in (extras or {}).items():
            z.writestr(name, content)
    return buf.getvalue()


def role(concepts, definition="영업활동으로 인한 현금흐름"):
    locs = "".join(f'<l:loc a:href="ifrs.xsd#ifrs-full_{c}" a:label="x{j}"/>' for j, c in enumerate(concepts))
    return f'<l:linkbase xmlns:l="http://www.xbrl.org/2003/linkbase" xmlns:a="http://www.w3.org/1999/xlink"><l:roleType roleURI="urn:note"><l:definition>{definition}</l:definition></l:roleType><l:presentationLink a:role="urn:note">{locs}</l:presentationLink></l:linkbase>'


def run(facts, contexts=None, extras=None, **kw):
    return extract_dna(archive(instance(contexts if contexts is not None else ctx(), facts), extras),
                       scope=kw.get("scope", "CFS"), receipt=RECEIPT,
                       periods={"current": {"start": "2026-01-01", "end": "2026-09-30", "cfo": 1000}})


class XBRLTests(unittest.TestCase):
    def test_standard_total(self):
        r = run(fact(CFO, 1000) + fact(TOTAL, 40))
        self.assertEqual(r["periods"]["current"]["value"], 40)
        self.assertEqual(r["status"], "OK")

    def test_note_generic_requires_role(self):
        name = "DepreciationAndAmortisationExpense"
        f = fact(CFO, 1000) + fact(name, 40)
        self.assertEqual(run(f)["status"], "HOLD")
        self.assertEqual(run(f, extras={"pre.xml": role([name])})["status"], "OK")
        self.assertEqual(run(f, extras={"pre.xml": role([name], "유형자산")})["status"], "HOLD")

    def test_components(self):
        r = run(fact(CFO, 1000) + fact(DEP, 30) + fact(AMORT, 10))
        self.assertEqual(r["periods"]["current"]["value"], 40)

    def test_total_not_double_counted(self):
        r = run(fact(CFO, 1000) + fact(TOTAL, 40) + fact(DEP, 30) + fact(AMORT, 10))
        self.assertEqual(r["periods"]["current"]["value"], 40)

    def test_conflicting_total(self):
        r = run(fact(CFO, 1000) + fact(TOTAL, 40) + fact(TOTAL, 41))
        self.assertEqual(r["status"], "HOLD")

    def test_identical_duplicate(self):
        r = run(fact(CFO, 1000) + fact(TOTAL, 40) * 2)
        self.assertEqual(r["periods"]["current"]["value"], 40)

    def test_conflicting_components(self):
        r = run(fact(CFO, 1000) + fact(TOTAL, 40) + fact(DEP, 30) + fact(AMORT, 20))
        self.assertEqual(r["status"], "HOLD")

    def test_partial_is_not_total(self):
        self.assertEqual(run(fact(CFO, 1000) + fact(DEP, 30))["status"], "HOLD")

    def test_zero_is_explicit(self):
        r = run(fact(CFO, 1000) + fact(DEP, 30) + fact(AMORT, 0))
        self.assertEqual(r["periods"]["current"]["value"], 30)

    def test_wrong_scope(self):
        self.assertEqual(run(fact(CFO, 1000) + fact(TOTAL, 40), ctx(scope="SeparateMember"))["status"], "HOLD")
        self.assertEqual(run(fact(CFO, 1000) + fact(TOTAL, 40), ctx(scope="SeparateMember"), scope="OFS")["status"], "OK")

    def test_scope_default_rejected(self):
        self.assertEqual(run(fact(CFO, 1000) + fact(TOTAL, 40), ctx(axis=False))["status"], "HOLD")

    def test_segment_rejected(self):
        cs = ctx() + ctx(cid="seg", extra='<d:explicitMember dimension="i:BusinessSegmentsAxis">e:A</d:explicitMember>')
        self.assertEqual(run(fact(CFO, 1000) + fact(TOTAL, 40, "seg"), cs)["status"], "HOLD")

    def test_wrong_currency(self):
        self.assertEqual(run(fact(CFO, 1000) + fact(TOTAL, 40, unit="usd"))["status"], "HOLD")

    def test_wrong_period(self):
        cs = ctx() + ctx(cid="other", start="2026-07-01")
        self.assertEqual(run(fact(CFO, 1000) + fact(TOTAL, 40, "other"), cs)["status"], "HOLD")

    def test_wrong_entity(self):
        cs = ctx() + ctx(cid="other", entity="DIFFERENT")
        self.assertEqual(run(fact(CFO, 1000) + fact(TOTAL, 40, "other"), cs)["status"], "HOLD")

    def test_anchor_mismatch(self):
        self.assertEqual(run(fact(CFO, 999) + fact(TOTAL, 40))["status"], "HOLD")

    def test_extension_spoof_not_used(self):
        r = run(fact(CFO, 1000) + fact(TOTAL, 40, prefix="e"))
        self.assertEqual(r["status"], "HOLD")
        self.assertIn(TOTAL, r["candidate_extension_concepts"])

    def test_xbrl_decimals_not_scale(self):
        self.assertEqual(run(fact(CFO, 1000) + fact(TOTAL, "9007199254740993"))["periods"]["current"]["value"], 9007199254740993)

    def test_unsafe_xml(self):
        blob = archive('<!DOCTYPE a [<!ENTITY q "x">]><a>&q;</a>')
        r = extract_dna(blob, scope="CFS", receipt=RECEIPT, periods={"p": {"start": "2026-01-01", "end": "2026-09-30", "cfo": 1}})
        self.assertEqual(r["reason"], "UNSAFE_XML")

    def test_status_xml(self):
        r = extract_dna(b"<result><status>013</status></result>", scope="CFS", receipt=RECEIPT,
                        periods={"p": {"start": "2026-01-01", "end": "2026-09-30", "cfo": 1}})
        self.assertEqual(r["reason"], "DART_STATUS_013")

    def test_duplicate_context(self):
        self.assertEqual(run(fact(CFO, 1000) + fact(TOTAL, 40), ctx() + ctx())["status"], "HOLD")

    def test_receipt(self):
        self.assertEqual(receipt_from_rows([{"rcept_no": RECEIPT}]), RECEIPT)
        self.assertIsNone(receipt_from_rows([{"rcept_no": RECEIPT}, {}]))

    def test_ttm_all_periods_and_conflict(self):
        cs = ctx() + ctx("p", start="2025-01-01", end="2025-09-30")
        cur = archive(instance(cs, fact(CFO, 1000) + fact(TOTAL, 40) + fact(CFO, 800, "p") + fact(TOTAL, 30, "p")))
        ann = archive(instance(ctx(start="2025-01-01", end="2025-12-31"), fact(CFO, 1200) + fact(TOTAL, 50)))
        class Dart:
            def raw(self, endpoint, **kw):
                return ann if kw["reprt_code"] == "11011" else cur
        args = dict(current_rows=[{"rcept_no": RECEIPT}], annual_rows=[{"rcept_no": "20260310000001"}],
                    current={"cfo": 1000, "_prev": {"cfo": 800}}, annual={"cfo": 1200},
                    year="2026", report="11014", scope="CFS")
        r = recover_ttm(Dart(), **args)
        self.assertEqual((r["status"], r["ttm"]), ("OK", 60))
        args["current"]["dna"] = 41
        self.assertEqual(recover_ttm(Dart(), **args)["reason"], "API_XBRL_CONFLICT")

    def test_negative_conflict_is_not_ignored(self):
        r = run(fact(CFO, 1000) + fact(TOTAL, 40) + fact(TOTAL, -40))
        self.assertEqual(r["periods"]["current"]["reason"], "NEGATIVE_DNA_FACT")

    def test_different_annual_entity_is_held(self):
        cs = ctx() + ctx("p", start="2025-01-01", end="2025-09-30")
        cur = archive(instance(cs, fact(CFO, 1000) + fact(TOTAL, 40) + fact(CFO, 800, "p") + fact(TOTAL, 30, "p")))
        ann = archive(instance(ctx(start="2025-01-01", end="2025-12-31", entity="OTHER"),
                               fact(CFO, 1200) + fact(TOTAL, 50)))
        class Dart:
            def raw(self, endpoint, **kw):
                return ann if kw["reprt_code"] == "11011" else cur
        r = recover_ttm(Dart(), current_rows=[{"rcept_no": RECEIPT}],
                        annual_rows=[{"rcept_no": "20260310000001"}],
                        current={"cfo": 1000, "_prev": {"cfo": 800}}, annual={"cfo": 1200},
                        year="2026", report="11014", scope="CFS")
        self.assertEqual(r["reason"], "ENTITY_CHANGED_ACROSS_REPORTS")

    def test_annual_needs_only_one_report(self):
        ann = archive(instance(ctx(start="2025-01-01", end="2025-12-31"), fact(CFO, 1200) + fact(TOTAL, 50)))
        class Dart:
            def raw(self, endpoint, **kw):
                return ann
        r = recover_ttm(Dart(), current_rows=[{"rcept_no": RECEIPT}], annual_rows=[],
                        current={"cfo": 1200}, annual={}, year=2025, report="11011", scope="CFS")
        self.assertEqual((r["status"], r["ttm"]), ("OK", 50))


if __name__ == "__main__":
    unittest.main()
