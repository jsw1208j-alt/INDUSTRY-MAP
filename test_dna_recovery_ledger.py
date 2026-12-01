import copy
import unittest
from tools.dna_recovery_ledger import candidate, approve, overlay, coverage, digest
from tools.dna_recovery_batch import targets

class RecoveryLedgerTest(unittest.TestCase):
    def setUp(self):
        self.snap={"src":"dart","cur":"KRW","end":"3Q26","t":"2026-11-16","ttm":{"cfo":5}}
        def period(n):
            return {"components":{"dep":n,"rou":0,"amort":0},"value":n,
                    "scale":1000,"cash":1000,"file":"report.xml","title":"25. 연결현금흐름표 (연결)"}
        self.result={"status":"OK","reason":"VERIFIED_DOCUMENT","ttm":1000000000,
                     "current":{"status":"OK","scope":"CFS","receipt":"20261116001915","periods":{"current":period(800000000),"prior":period(500000000)}},
                     "annual":{"status":"OK","scope":"CFS","receipt":"20260310003071","periods":{"current":period(700000000)}}}
        self.anchors={"current":1000,"prior_ytd":1000,"prior_annual":1000}
        self.observed="2026-12-01T01:34:45+00:00"
    def record(self):
        return candidate("semco",self.snap,"CFS",self.result,self.observed,{"run_id":"test"},self.anchors)
    def test_asof_no_backdating(self):
        rec=self.record()
        book=[]
        self.assertTrue(approve(book,rec,"2026-12-01T02:00:00+00:00","manual"))
        self.assertEqual(overlay("semco",self.snap,book,"2026-11-30T00:00:00+00:00"),self.snap)
        self.assertEqual(overlay("semco",self.snap,book,"2026-12-01T01:50:00+00:00"),self.snap)
        self.assertEqual(overlay("semco",self.snap,book,"2026-12-01T02:00:00+00:00")["ttm"]["dna"],10.0)
        self.assertNotIn("dna",self.snap["ttm"])
        self.assertFalse(approve(book,rec,"2026-12-01T02:00:00+00:00","manual"))
        self.assertEqual(coverage({"semco":[self.snap]},book,"2026-12-01T02:00:00+00:00")["added"],1)
    def test_wrong_vintage(self):
        self.snap["t"]="2026-11-17"
        with self.assertRaises(ValueError): self.record()
    def test_no_overwrite(self):
        self.snap["ttm"]["dna"]=0
        with self.assertRaises(ValueError): self.record()
    def test_bad_anchor(self):
        self.anchors["current"]=5000
        with self.assertRaises(ValueError): self.record()
    def test_bad_ttm(self):
        self.result["ttm"]+=1
        with self.assertRaises(ValueError): self.record()
    def test_conflicting_versions_hold(self):
        a=self.record()
        self.result["current"]["periods"]["current"]["components"]["dep"]+=1000
        self.result["current"]["periods"]["current"]["value"]+=1000
        self.result["ttm"]+=1000
        b=self.record()
        book=[]
        for rec in (a,b):
            approve(book,rec,"2026-12-01T02:00:00+00:00","manual")
        self.assertEqual(overlay("semco",self.snap,book,"2026-12-01T02:00:00+00:00"),self.snap)
    def test_other_snapshot_not_overlaid(self):
        book=[]
        approve(book,self.record(),"2026-12-01T02:00:00+00:00","manual")
        different=copy.deepcopy(self.snap)
        different["ttm"]["cfo"]=6
        self.assertEqual(overlay("semco",different,book,"2026-12-01T02:00:00+00:00"),different)
    def test_bounded_targets(self):
        book={"semco":[self.snap],"noncalendar":[dict(self.snap,end="4Q26")],"valid":[dict(self.snap,ttm={"dna":0})]}
        self.assertEqual(targets(book),["semco"])
        self.assertEqual(targets(book,0,24),["semco"])
        with self.assertRaises(ValueError):targets(book,0,25)

    def test_typed_adjustment_anchor(self):
        for rep in (self.result["current"],self.result["annual"]):
            for p in rep["periods"].values():
                p.update(cash=None,anchor_kind="adjustments",anchor_value=1000)
        self.anchors={k:{"adjustments":1000} for k in self.anchors}
        self.assertEqual(self.record()["periods"]["current"]["anchor_kind"],"adjustments")

    def test_explicit_rou_included_ledger(self):
        for rep in (self.result["current"],self.result["annual"]):
            for p in rep["periods"].values():
                comp=p["components"]
                comp["dep_incl_rou"]=comp.pop("dep")+comp.pop("rou")
        self.assertIn("dep_incl_rou",self.record()["periods"]["current"]["components"])

    def test_materiality_ledger_and_exact_ttm(self):
        p=self.result["current"]["periods"]["current"]
        p["cash"]=1000000000
        self.anchors["current"]=1000100000
        self.assertEqual(self.record()["periods"]["current"]["materiality_checks"]["cash"]["difference_won"],-100000)
        self.anchors["current"]=1000100001
        with self.assertRaises(ValueError): self.record()
