import unittest
from copy import deepcopy
from tools.dna_asset_coverage import parse_matrix, build_coverage,valid_coverage
from test_dart_document_notes import doc, R
from tools.dart_document_notes import extract_document

def matrix(classes,values,mode="net"):
    # synthetic source rows, with verified class totals
    sign=-1 if mode=="net" else 1
    return [["구분",*classes,"합계"],
            ["기초 장부금액" if mode=="net" else "기초 감가상각누계액",*[str(v*2) for v in values],str(sum(values)*2)],
            ["감가상각비",*[str(sign*v) for v in values],str(sign*sum(values))],
            ["기말 장부금액" if mode=="net" else "기말 감가상각누계액",*[str((2+sign)*v) for v in values],str((2+sign)*sum(values))]]

def entry(rows,kind,block,mode="net",period="current"):
    p=parse_matrix(rows,kind,period,1,mode)
    assert p is not None,(kind,rows)
    return {"kind":kind,"scope":"CFS","period":period,"scale":1,"mode":mode,"title":kind,"file":"doc.xml","block":block,"rows":rows,**p}

class CoverageTest(unittest.TestCase):
    def test_embedded_rou_columns(self):
        a=entry(matrix(["건물","사용권자산"],[2817400000,153000000]),"ppe",1)
        p=build_coverage([a],R,"CFS","current",2970400000,None,{"ppe"})
        self.assertTrue(valid_coverage(p,R,"CFS","current",2970400000,None))
        self.assertEqual(p["includes"],["ppe","rou"])
        self.assertEqual(p["by_class"]["rou"],153000000)

    def test_row_orientation_and_ip(self):
        a=entry(matrix(["건물","기계장치"],[1000000000,2000000000]),"ppe",1)
        row=[["구분","기초 장부금액","감가상각비","기말 장부금액"],["건물","2000000000","-1000000000","1000000000"],["합계","2000000000","-1000000000","1000000000"]]
        b=entry(row,"rou",2)
        c=entry(matrix(["토지","건물"],[0,500000000]),"ip",3)
        self.assertEqual(b["orientation"],"classes_rows")
        p=build_coverage([a,b,c],R,"CFS","current",4500000000,None,{"ppe","rou","ip"})
        self.assertEqual(p["includes"],["ppe","rou","ip"])
        self.assertTrue(valid_coverage(p,R,"CFS","current",4500000000,None))
        q=build_coverage([a,b,c],R,"CFS","current",4000000000,500000000,{"ppe","rou","ip"})
        self.assertEqual(q["includes"],["ppe","rou"])
        self.assertIsNone(build_coverage([a,b,c],R,"CFS","current",4500000000,500000000,{"ppe","rou","ip"}))

    def test_accumulated_depreciation(self):
        a=entry(matrix(["건물","사용권자산"],[15000000000,200000000],"accum"),"ppe",1,"accum")
        self.assertEqual(a["basis"],"accum")
        self.assertIsNotNone(build_coverage([a],R,"CFS","current",15200000000,None,{"ppe"}))
        self.assertIsNone(parse_matrix(a["rows"],"ppe","current",1,"ambiguous"))

    def test_conflict_and_tamper(self):
        a=entry(matrix(["건물","사용권자산"],[1000000000,200000000]),"ppe",1)
        b=entry(matrix(["건물","차량운반구"],[100000000,200000000]),"rou",2)
        self.assertIsNone(build_coverage([a,b],R,"CFS","current",1200000000,None,{"ppe","rou"}))
        p=build_coverage([a],R,"CFS","current",1200000000,None,{"ppe"})
        bad=deepcopy(p); bad["entries"][0]["rows"][-1][-1]="0"
        self.assertFalse(valid_coverage(bad,R,"CFS","current",1200000000,None))
        self.assertFalse(valid_coverage(p,R,"OFS","current",1200000000,None))
        self.assertFalse(valid_coverage(p,R,"CFS","prior",1200000000,None))

    def test_missing_class_or_ip_not_zero(self):
        a=entry(matrix(["건물","기계장치"],[1000000000,200000000]),"ppe",1)
        self.assertIsNone(build_coverage([a],R,"CFS","current",1200000000,None,{"ppe"}))
        b=entry(matrix(["건물","차량운반구"],[100000000,200000000]),"rou",2)
        self.assertIsNone(build_coverage([a,b],R,"CFS","current",1500000000,None,{"ppe","rou","ip"}))

    def test_live_shape_fixture_end_to_end(self):
        # Synthetic layout based on the ABL cash-flow amount, not original XML.
        def tbl(rows):
            return "<TABLE>"+"".join("<TR>"+"".join("<TD>"+c+"</TD>" for c in row)+"</TR>" for row in rows)+"</TABLE>"
        a=matrix(["건물","사용권자산"],[2817400000,153000000])
        x="<P>10. 유형자산 (연결)</P><P>당분기 (단위: 원)</P>"+tbl(a)
        x+="<P>19. 현금흐름표 (연결)</P><P>당분기 (단위: 원)</P>"+tbl([["감가상각비","2970400000"],["무형자산상각비","88516000"],["영업활동에서 창출된 현금","10000000000"]])
        # A quarterly extraction uses current + prior anchors; a second explicit
        # prior period is supplied only to exercise period isolation.
        x=x.replace("<P>19. 현금흐름표 (연결)</P>","<P>전분기 (단위: 원)</P>"+tbl(a)+"<P>19. 현금흐름표 (연결)</P>")
        x+="<P>전분기 (단위: 원)</P>"+tbl([["감가상각비","2970400000"],["무형자산상각비","88516000"],["영업활동에서 창출된 현금","10000000000"]])
        z=extract_document(doc(x,"보고서"),scope="CFS",anchors={"current":10000000000,"prior":10000000000},receipt=R)
        self.assertEqual(z["status"],"OK")
        self.assertEqual(z["periods"]["current"]["value"],3058916000)
        self.assertEqual(z["periods"]["current"]["rou_inclusion_evidence"]["method"],"asset_class_coverage_v1")

    def test_bad_total_and_unknown_columns(self):
        a=matrix(["건물","사용권자산"],[1000000000,200000000])
        a[-1][-1]="0"
        self.assertIsNone(parse_matrix(a,"ppe","current",1,"net"))
        a=matrix(["기타자산","사용권자산"],[1000000000,200000000])
        self.assertIsNone(parse_matrix(a,"ppe","current",1,"net"))

    def test_scope_bound_per_entry(self):
        a=entry(matrix(["건물","사용권자산"],[1000000000,200000000]),"ppe",1)
        a["scope"]="OFS"
        self.assertIsNone(build_coverage([a],R,"CFS","current",1200000000,None,{"ppe"}))

    def test_single_asset_column_total(self):
        a=entry(matrix(["건물"],[1000000000]),"rou",1)
        self.assertEqual(a["by_class"],{"rou":1000000000})
