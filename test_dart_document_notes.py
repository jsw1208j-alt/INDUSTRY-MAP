import io
import unittest
import zipfile
from tools.dart_document_notes import extract_document, recover_document, find_anchor, all_anchors

R = "20261116001915"
A = "20260310003071"
# Transcribed disclosure values (thousand KRW), NOT a copy of the original XML.
# https://samara.kr/disclosure/20261116001915
# https://samara.kr/disclosure/20260310003071
CUR = (716901987, 23581767, 30356085, 2488690782)
PRE = (634868694, 20387337, 30984556, 1234492255)
ANN = (862136548, 21413282, 41129585, 1539062433)


def table(period, values, unit="천원"):
    names = ("감가상각비", "사용권자산감가상각비", "무형자산상각비", "영업활동에서 창출된 현금")
    rows = "".join(f"<TR><TD>{n}</TD><TD>{v:,}</TD></TR>" for n,v in zip(names,values))
    return f"<P>{period} (단위 : {unit})</P><TABLE>{rows}</TABLE>"


def doc(tables, title="25. 연결현금흐름표 (연결)"):
    b = io.BytesIO()
    with zipfile.ZipFile(b,"w") as z:
        z.writestr("doc.xml", f"<DOCUMENT><BODY><P>{title}</P><P>영업활동현금흐름</P>{tables}</BODY></DOCUMENT>")
    return b.getvalue()


def anchor(c,p=None,receipt=R):
    return [{"rcept_no":receipt,"sj_div":"CF","account_nm":"영업활동에서 창출된 현금 (주25)",
             "thstrm_amount":str(c),"frmtrm_amount":str(p) if p is not None else None}]


class DocumentNoteTest(unittest.TestCase):
    def test_real_transcribed_values(self):
        a = extract_document(doc(table("당분기",CUR)+table("전분기",PRE)), scope="CFS",
            anchors={"current":CUR[3]*1000,"prior":PRE[3]*1000},receipt=R)
        self.assertEqual(a["periods"]["current"]["value"],770839839000)
        self.assertEqual(a["periods"]["prior"]["value"],686240587000)

    def test_ttm_recovery(self):
        class Dart:
            def raw(self,endpoint,**kw):
                self_endpoint=endpoint
                return doc(table("당기",ANN)) if kw["rcept_no"]==A else doc(table("당분기",CUR)+table("전분기",PRE))
        r=recover_document(Dart(), current_rows=anchor(2488690782250,1234492254539),
            annual_rows=anchor(1539062432845,receipt=A),current={},annual={},year=2026,report="11014",scope="CFS")
        self.assertEqual((r["status"],r["ttm"]),("OK",1009278667000))

    def test_scope(self):
        r=extract_document(doc(table("당분기",CUR),"25. 현금흐름표 (별도)"),scope="CFS",anchors={"current":CUR[3]*1000},receipt=R)
        self.assertEqual(r["status"],"HOLD")

    def test_wrong_unit(self):
        r=extract_document(doc(table("당분기",CUR,"백만원")),scope="CFS",anchors={"current":CUR[3]*1000},receipt=R)
        self.assertEqual(r["status"],"HOLD")

    def test_conflicting_cash(self):
        r=extract_document(doc(table("당분기",CUR)),scope="CFS",anchors={"current":100},receipt=R)
        self.assertEqual(r["status"],"HOLD")

    def test_duplicate_table(self):
        r=extract_document(doc(table("당분기",CUR)*2),scope="CFS",anchors={"current":CUR[3]*1000},receipt=R)
        self.assertEqual(r["status"],"HOLD")

    def test_missing_rou(self):
        x=table("당분기",CUR).replace("<TR><TD>사용권자산감가상각비</TD><TD>23,581,767</TD></TR>","")
        self.assertEqual(extract_document(doc(x),scope="CFS",anchors={"current":CUR[3]*1000},receipt=R)["status"],"HOLD")

    def test_anchor_not_net_cfo(self):
        self.assertIsNone(find_anchor([{"sj_div":"CF","account_nm":"영업활동현금흐름","thstrm_amount":"1"}],"thstrm_amount"))

    def test_other_note(self):
        r=extract_document(doc(table("당분기",CUR),"10. 유형자산 (연결)"),scope="CFS",anchors={"current":CUR[3]*1000},receipt=R)
        self.assertEqual(r["status"],"HOLD")

    def test_external_dart_dtd_not_loaded(self):
        b=io.BytesIO()
        with zipfile.ZipFile(b,"w") as z:
            z.writestr("doc.xml", '<!DOCTYPE DOCUMENT SYSTEM "dart3.dtd"><DOCUMENT><P>25. 연결현금흐름표 (연결)</P>'+table("당분기",CUR)+'</DOCUMENT>')
        self.assertEqual(extract_document(b.getvalue(),scope="CFS",anchors={"current":CUR[3]*1000},receipt=R)["status"],"OK")

    def test_internal_dtd_rejected(self):
        b=io.BytesIO()
        with zipfile.ZipFile(b,"w") as z:
            z.writestr("doc.xml", '<!DOCTYPE DOCUMENT [<!ENTITY evil "abc">]><DOCUMENT>&evil;</DOCUMENT>')
        self.assertEqual(extract_document(b.getvalue(),scope="CFS",anchors={"current":1},receipt=R)["status"],"HOLD")

    def test_actual_header_layout_and_literal_ampersand(self):
        def header(p):
            return f"<TABLE><TR><TD>{p}</TD><TD>(단위 : 천원)</TD></TR></TABLE>"
        def data(v):
            return table("당분기",v).split("</P>",1)[1]
        xml = "<DOCUMENT><BODY><P>R&D Center; No.80&96</P><P>25. 연결현금흐름표 (연결)</P>"+header("당분기")+data(CUR)+header("전분기")+data(PRE)+"</BODY></DOCUMENT>"
        b=io.BytesIO()
        with zipfile.ZipFile(b,"w") as z:
            z.writestr(R+".xml",xml)
            z.writestr(R+"_00761.xml","<INVALID>")
        a=extract_document(b.getvalue(),scope="CFS",anchors={"current":CUR[3]*1000,"prior":PRE[3]*1000},receipt=R)
        self.assertEqual(a["status"],"OK")
        self.assertEqual(a["periods"]["current"]["value"],770839839000)
        self.assertEqual(a["periods"]["prior"]["value"],686240587000)
        self.assertEqual(a["xml_repairs"][0]["literal_ampersands"],2)

    def test_unknown_named_entity_remains_invalid(self):
        x=doc(table("당분기",CUR))
        b=io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(x)) as z, zipfile.ZipFile(b,"w") as w:
            w.writestr(R+".xml",z.read("doc.xml").replace(b"<BODY>",b"<BODY><P>&unknown;</P>"))
        self.assertEqual(extract_document(b.getvalue(),scope="CFS",anchors={"current":CUR[3]*1000},receipt=R)["status"],"HOLD")

    def test_ambiguous_archive_rejected(self):
        b=io.BytesIO()
        with zipfile.ZipFile(b,"w") as z:
            z.writestr("a.xml","<DOCUMENT/>")
            z.writestr("b.xml","<DOCUMENT/>")
        self.assertEqual(extract_document(b.getvalue(),scope="CFS",anchors={"current":1},receipt=R)["reason"],"PRIMARY_DOCUMENT_UNVERIFIED")

    def test_two_period_columns_still_held(self):
        x="<P>(단위 : 천원)</P><TABLE><TR><TD>과목</TD><TD>당분기</TD><TD>전분기</TD></TR><TR><TD>감가상각비</TD><TD>10</TD><TD>20</TD></TR></TABLE>"
        self.assertEqual(extract_document(doc(x),scope="CFS",anchors={"current":1},receipt=R)["status"],"HOLD")

    def test_invalid_unrelated_markup_strict_note_fragments(self):
        def header(p):
            return f"<TABLE><TR><TD>{p}</TD><TD>(단위 : 천원)</TD></TR></TABLE>"
        def data(v):
            return table("당분기",v).split("</P>",1)[1]
        xml = "<DOCUMENT><BODY><P>unrelated 5 < 10</P><P>25. 연결현금흐름표 (연결)</P>"+header("당분기")+data(CUR)+header("전분기")+data(PRE)+"<P>26. 기타</P></BODY></DOCUMENT>"
        b=io.BytesIO()
        with zipfile.ZipFile(b,"w") as z:
            z.writestr(R+".xml",xml)
        a=extract_document(b.getvalue(),scope="CFS",anchors={"current":CUR[3]*1000,"prior":PRE[3]*1000},receipt=R)
        self.assertEqual(a["status"],"OK")
        self.assertEqual(a["xml_repairs"][0]["parse_mode"],"strict_note_fragments")

    def test_invalid_target_table_not_recovered(self):
        xml = "<DOCUMENT><BODY><P>bad < 10</P><P>25. 연결현금흐름표 (연결)</P>"+table("당분기",CUR).replace("<TD>716,901,987</TD>","<TD>716,901,987 < 2</TD>")+"</BODY></DOCUMENT>"
        b=io.BytesIO()
        with zipfile.ZipFile(b,"w") as z:
            z.writestr(R+".xml",xml)
        a=extract_document(b.getvalue(),scope="CFS",anchors={"current":CUR[3]*1000},receipt=R)
        self.assertEqual(a["status"],"HOLD")

    def test_real_anchor_ids_and_label_variants(self):
        rows=[{"sj_div":"CF","account_id":"ifrs-full_CashFlowsFromUsedInOperations","account_nm":"영업활동으로 인한 현금흐름","thstrm_amount":"-19554687798"}]
        self.assertEqual(find_anchor(rows,"thstrm_amount"),-19554687798)
        rows=[{"sj_div":"CF","account_id":"dart_NetCashflowsFromUsedInOperations","account_nm":"1. 영업활동에서 창출된 현금","thstrm_amount":"-23946895756"}]
        self.assertEqual(find_anchor(rows,"thstrm_amount"),-23946895756)
        rows=[{"sj_div":"CF","account_nm":"영업으로부터 창출된 현금흐름","thstrm_amount":"123"}]
        self.assertEqual(find_anchor(rows,"thstrm_amount"),123)

    def test_adjustment_anchor_not_cash(self):
        rows=[{"sj_div":"CF","account_id":"ifrs-full_AdjustmentsForReconcileProfitLoss","account_nm":"비현금항목의 조정","thstrm_amount":"31008672226"}]
        self.assertIsNone(find_anchor(rows,"thstrm_amount"))
        self.assertEqual(all_anchors(rows,"thstrm_amount"),{"adjustments":31008672226})
        x=table("당분기",CUR).replace("영업활동에서 창출된 현금","비현금항목의 조정 합계")
        a=extract_document(doc(x),scope="CFS",anchors={"current":{"adjustments":CUR[3]*1000}},receipt=R)
        self.assertEqual(a["status"],"OK")
        self.assertEqual(a["periods"]["current"]["anchor_kind"],"adjustments")
        self.assertEqual(extract_document(doc(x),scope="CFS",anchors={"current":{"cash":CUR[3]*1000}},receipt=R)["status"],"HOLD")

    def test_conflicting_two_anchors_held(self):
        x=table("당분기",CUR).replace("</TABLE>","<TR><TD>비현금항목의 조정</TD><TD>50</TD></TR></TABLE>")
        a=extract_document(doc(x),scope="CFS",anchors={"current":{"cash":CUR[3]*1000,"adjustments":60000}},receipt=R)
        self.assertEqual(a["status"],"HOLD")

    def test_conflicting_api_cash_held(self):
        rows=[{"sj_div":"CF","account_id":"ifrs-full_CashFlowsFromUsedInOperations","thstrm_amount":str(x)} for x in (1,2)]
        self.assertIsNone(find_anchor(rows,"thstrm_amount"))

    def test_dongbu_explicit_non_cash_alias(self):
        rows=[{"sj_div":"CF","account_nm":"기타 현금의 유출 없는 수익ㆍ비용등","thstrm_amount":"54244441700"}]
        self.assertEqual(all_anchors(rows,"thstrm_amount"),{"adjustments":54244441700})

    def test_two_periods_and_subsection_total(self):
        names=["감가상각비","사용권자산감가상각비","무형자산상각비","합계"]
        rows="".join(f"<TR><TD>{n}</TD><TD>{x:,}</TD><TD>{y:,}</TD></TR>" for n,x,y in zip(names,CUR,PRE))
        x="<P>25.1 비현금항목의 조정</P><P>(단위 : 천원)</P><TABLE><TR><TD>구 분</TD><TD>당분기</TD><TD>전분기</TD></TR>"+rows+"</TABLE>"
        a=extract_document(doc(x),scope="CFS",anchors={"current":{"adjustments":CUR[3]*1000},"prior":{"adjustments":PRE[3]*1000}},receipt=R)
        self.assertEqual(a["status"],"OK")
        self.assertEqual(a["periods"]["current"]["value"],770839839000)
        self.assertEqual(a["periods"]["prior"]["value"],686240587000)

    def test_generic_total_requires_adjustment_subsection(self):
        x=table("당분기",CUR).replace("영업활동에서 창출된 현금","합계")
        a=extract_document(doc(x),scope="CFS",anchors={"current":{"adjustments":CUR[3]*1000}},receipt=R)
        self.assertEqual(a["status"],"HOLD")

    def test_explicit_rou_included(self):
        x=table("당분기",CUR).replace("<TR><TD>사용권자산감가상각비</TD><TD>23,581,767</TD></TR>","").replace("<TD>감가상각비</TD>","<TD>감가상각비(사용권자산 포함)</TD>")
        a=extract_document(doc(x),scope="CFS",anchors={"current":CUR[3]*1000},receipt=R)
        self.assertEqual(a["status"],"OK")
        self.assertEqual(a["periods"]["current"]["value"],747258072000)

    def test_explicit_rou_included_and_separate_rou_is_held(self):
        x=table("당분기",CUR).replace("<TD>감가상각비</TD>","<TD>감가상각비(사용권자산 포함)</TD>")
        self.assertEqual(extract_document(doc(x),scope="CFS",anchors={"current":CUR[3]*1000},receipt=R)["status"],"HOLD")

    def test_middle_dot_normalization(self):
        for dot in ("ㆍ","·","ᆞ","･","・"):
            rows=[{"sj_div":"CF","account_nm":"기타 현금의 유출 없는 수익"+dot+"비용등","thstrm_amount":"54244441700"}]
            self.assertEqual(all_anchors(rows,"thstrm_amount"),{"adjustments":54244441700})

class ReviewedROUTest(unittest.TestCase):
    def test_proof_is_exact_and_never_supplies_amount(self):
        from tools.dna_rou_evidence import reviewed_proof
        r="20261116000562"
        self.assertIsNotNone(reviewed_proof(r,"CFS","current",655519467000))
        for args in [(r,"OFS","current",655519467000),(r,"CFS","prior",655519467000),
                     (r,"CFS","current",655519467001),("20261116000000","CFS","current",655519467000)]:
            self.assertIsNone(reviewed_proof(*args))

    def test_document_proof_requires_actual_note_and_anchor(self):
        r="20261116000562"
        x=table("당분기",(655519467,0,23271806,967214929)).replace(
            "<TR><TD>사용권자산감가상각비</TD><TD>0</TD></TR>","")
        z=doc(x)
        result=extract_document(z,scope="CFS",anchors={"current":967214929000},receipt=r)
        self.assertEqual(result["status"],"OK")
        p=result["periods"]["current"]
        self.assertEqual(p["value"],678791273000)
        self.assertEqual(p["rou_inclusion_evidence"]["dep_won"],655519467000)
        self.assertEqual(extract_document(z,scope="CFS",anchors={"current":1},receipt=r)["status"],"HOLD")
        self.assertEqual(extract_document(z,scope="CFS",anchors={"current":967214929000},receipt=R)["status"],"HOLD")


class CommonLayoutTest(unittest.TestCase):
    def pair(self, cash=True, merged_data=False, footnote=False):
        names=["유형자산감가상각비(*1)" if footnote else "감가상각비","사용권자산상각비","무형자산상각비","(4) 영업에서 창출된 현금" if cash else "합계"]
        span=' COLSPAN="2"' if merged_data else ""
        rows="".join(f"<TR><TD{span if i==0 else ''}>{n}</TD><TD>{x:,}</TD><TD>{y:,}</TD></TR>" for i,(n,x,y) in enumerate(zip(names,CUR,PRE)))
        return '<TABLE><TR><TD COLSPAN="3">(단위: 천원)</TD></TR><TR><TD>구 분</TD><TD>당분기</TD><TD>전분기</TD></TR>'+rows+"</TABLE>"

    def anchors(self):
        return {"current":CUR[3]*1000,"prior":PRE[3]*1000}

    def test_nested_wrapper_internal_unit_and_footnote(self):
        x="<TABLE><TR><TD><P>영업활동에서 창출된 현금</P>"+self.pair(footnote=True)+"</TD></TR></TABLE>"
        a=extract_document(doc(x),scope="CFS",anchors=self.anchors(),receipt=R)
        self.assertEqual(a["status"],"OK")
        self.assertEqual(a["periods"]["current"]["value"],770839839000)
        self.assertEqual(a["periods"]["prior"]["value"],686240587000)

    def test_scope_inherited_from_explicit_section_only(self):
        x="<P>3. 연결재무제표 주석</P><P>33. 현금흐름표</P>"+self.pair()+"<P>5. 재무제표 주석</P><P>34. 현금흐름표</P>"+self.pair()
        a=extract_document(doc(x,"보고서"),scope="CFS",anchors=self.anchors(),receipt=R)
        self.assertEqual(a["status"],"OK")
        self.assertEqual(a["periods"]["current"]["title"],"33. 현금흐름표")
        a=extract_document(doc(self.pair(),"33. 현금흐름표"),scope="CFS",anchors=self.anchors(),receipt=R)
        self.assertEqual(a["status"],"HOLD")

    def test_dash_scope_and_conflicting_scope(self):
        a=extract_document(doc(self.pair(),"36. 현금흐름표 - 연결 (연결)"),scope="CFS",anchors=self.anchors(),receipt=R)
        self.assertEqual(a["status"],"OK")
        a=extract_document(doc(self.pair(),"36. 현금흐름표 - 별도 (연결)"),scope="CFS",anchors=self.anchors(),receipt=R)
        self.assertEqual(a["status"],"HOLD")

    def test_data_merge_does_not_shift_columns(self):
        a=extract_document(doc(self.pair(merged_data=True)),scope="CFS",anchors=self.anchors(),receipt=R)
        self.assertEqual(a["status"],"HOLD")

    def test_internal_unit_conflict_held(self):
        x=self.pair().replace("<TR><TD>구 분",'<TR><TD COLSPAN="3">(단위: 백만원)</TD></TR><TR><TD>구 분')
        self.assertEqual(extract_document(doc(x),scope="CFS",anchors=self.anchors(),receipt=R)["status"],"HOLD")

    def test_scope_fragment_recovery(self):
        x="<P>broken 5 < 10</P><P>3. 연결재무제표 주석</P><P>33. 현금흐름표</P>"+self.pair()+"<P>5. 재무제표 주석</P><P>34. 현금흐름표</P>"+self.pair()
        a=extract_document(doc(x,"보고서"),scope="CFS",anchors=self.anchors(),receipt=R)
        self.assertEqual(a["status"],"OK")
        self.assertEqual(a["xml_repairs"][0]["parse_mode"],"strict_note_fragments")


class AutomaticAccountingProofTest(unittest.TestCase):
    def asset(self,title,period,opening,dep,other=0):
        return f'<P>{title}</P><P>{period} (단위: 원)</P><TABLE><TR><TD></TD><TD>공시금액</TD></TR><TR><TD>기초 순장부금액</TD><TD>{opening}</TD></TR><TR><TD>취득</TD><TD>{other}</TD></TR><TR><TD>감가상각</TD><TD>({dep})</TD></TR><TR><TD>기말 순장부금액</TD><TD>{opening+other-dep}</TD></TR></TABLE>'

    def test_lxsemi_independent_exact_rollforward_sum(self):
        # LX 3Q26 reported depreciation values; opening/closing are synthetic test data.
        ppe=12256676867
        rou=8058204780
        dep=ppe+rou
        x=self.asset("13. 유형자산 (연결)","당분기",ppe*2,ppe)+self.asset("15. 리스 (연결)","당분기",rou*2,rou)
        x+='<P>27. 현금흐름표 (연결)</P><P>당분기 (단위: 원)</P><TABLE><TR><TD>감가상각비</TD><TD>'+str(dep)+'</TD></TR><TR><TD>무형자산상각비</TD><TD>8309853696</TD></TR><TR><TD>당기순이익조정을 위한 가감</TD><TD>44152735310</TD></TR></TABLE>'
        a=extract_document(doc(x,"보고서"),scope="CFS",anchors={"current":{"adjustments":44152735310}},receipt="20261116001373")
        self.assertEqual(a["status"],"OK")
        self.assertEqual(a["periods"]["current"]["value"],28624735343)
        self.assertEqual(a["periods"]["current"]["rou_inclusion_evidence"]["method"],"asset_rollforward_sum")
        wrong=x.replace(str(rou*2-rou)+"</TD></TR></TABLE>",str(rou-100001)+"</TD></TR></TABLE>",1)
        self.assertEqual(extract_document(doc(wrong,"보고서"),scope="CFS",anchors={"current":{"adjustments":44152735310}},receipt="20261116001373")["status"],"HOLD")
        wrong=x.replace("15. 리스 (연결)","15. 리스 (별도)")
        self.assertEqual(extract_document(doc(wrong,"보고서"),scope="CFS",anchors={"current":{"adjustments":44152735310}},receipt="20261116001373")["status"],"HOLD")

    def test_split_signed_adjustments(self):
        def dual(rows):
            return '<TABLE><TR><TD COLSPAN="3">(단위: 원)</TD></TR><TR><TD>구분</TD><TD>당분기</TD><TD>전분기</TD></TR>'+''.join(f'<TR><TD>{name}</TD><TD>{a}</TD><TD>{b}</TD></TR>' for name,a,b in rows)+'</TABLE>'
        exp=dual([("감가상각비",30,20),("사용권자산감가상각비",10,10),("무형자산상각비",5,4),("기타",55,46),("합계",100,80)])
        inc=dual([("이자수익",-20,-10),("기타",-10,-5),("합계",-30,-15)])
        x="<P>(2) 현금의 유출이 없는 비용 등의 가산내역</P>"+exp+"<P>(3) 현금의 유입이 없는 수익 등의 차감내역</P>"+inc
        a=extract_document(doc(x),scope="CFS",anchors={"current":{"adjustments":70},"prior":{"adjustments":65}},receipt=R)
        self.assertEqual(a["status"],"OK")
        self.assertEqual(a["periods"]["current"]["value"],45)
        self.assertEqual(a["periods"]["prior"]["value"],34)
        self.assertEqual(a["periods"]["current"]["split_adjustment_evidence"]["net"],70)
        self.assertEqual(extract_document(doc(x.replace("<TD>-30</TD>","<TD>-31</TD>")),scope="CFS",anchors={"current":{"adjustments":70},"prior":{"adjustments":65}},receipt=R)["status"],"HOLD")


class AnnualAndRoundingTest(unittest.TestCase):
    def test_annual_asset_totals_lx(self):
        # FY2025 disclosed total amounts. Class split below is synthetic,
        # used solely to exercise the multi-column header and sum checks.
        def asset(title,header,opening,moves,dep_idx,closing):
            labels=["기초 장부금액"]+["감가상각비, 유형자산" if i==dep_idx and "유형자산" in title else "감가상각" if i==dep_idx else "기타 변동 "+str(i) for i in range(len(moves))]+["기말 장부금액"]
            nums=[opening]+moves+[closing]
            rows="".join(f"<TR><TD>{name}</TD><TD>{v}</TD><TD>0</TD><TD>{v}</TD></TR>" for name,v in zip(labels,nums))
            return f'<P>{title}</P><P>당기 (단위: 원)</P><TABLE><TR><TD></TD><TD>건물</TD><TD>기타</TD><TD>{header}</TD></TR>{rows}</TABLE>'
        x=asset("15. 유형자산 (연결)","유형자산 합계",111129212477,[18301705638,-713671451,0,-15640641697,-460262630],3,112616342337)
        x+=asset("17. 리스 (연결)","자산 합계",37621013253,[14790655088,-9527197551,-10839051102,25685459],2,32071105147)
        x+='<P>32. 현금흐름표 (연결)</P><P>당기 (단위: 원)</P><TABLE><TR><TD>감가상각비</TD><TD>26479692799</TD></TR><TR><TD>무형자산상각비</TD><TD>10923893087</TD></TR><TR><TD>당기순이익조정을 위한 가감</TD><TD>70242277941</TD></TR></TABLE>'
        a=extract_document(doc(x,"보고서"),scope="CFS",anchors={"current":{"adjustments":70242277941}},receipt="20260318008585")
        self.assertEqual(a["status"],"OK")
        self.assertEqual(a["periods"]["current"]["value"],37403585886)
        self.assertEqual(a["periods"]["current"]["rou_inclusion_evidence"]["method"],"asset_rollforward_sum")
        bad=x.replace("<TD>건물</TD><TD>기타</TD><TD>유형자산 합계","<TD>사용권자산</TD><TD>기타</TD><TD>유형자산 합계",1)
        self.assertEqual(extract_document(doc(bad,"보고서"),scope="CFS",anchors={"current":{"adjustments":70242277941}},receipt="20260318008585")["status"],"HOLD")

    def test_contec_rounding_only_with_independent_cash_and_exact_detail(self):
        # Actual prior-YTD anchors; non-D&A detail condensed into a synthetic row.
        rows=[("(1) 분기순이익(손실)",-15845310),("(2) 조정",9467506),
              ("감가상각비",1931632),("무형자산상각비",3389776),("사용권자산상각비",852999),
              ("기타 조정 항목",3293099),("(3) 운전자본 조정",-10294853),
              ("(4) 영업에서 창출된 현금",-16672657)]
        x='<P>전분기 (단위: 천원)</P><TABLE>'+''.join(f"<TR><TD>{n}</TD><TD>{v}</TD></TR>" for n,v in rows)+"</TABLE>"
        anchors={"prior":{"cash":-16672657300,"adjustments":9467505414}}
        a=extract_document(doc(x),scope="CFS",anchors=anchors,receipt=R)
        self.assertEqual(a["status"],"OK")
        self.assertEqual(a["periods"]["prior"]["value"],6174407000)
        self.assertEqual(a["periods"]["prior"]["materiality_checks"]["adjustments"]["difference_won"],586)
        self.assertEqual(extract_document(doc(x),scope="CFS",anchors={"prior":{"adjustments":9467505414}},receipt=R)["status"],"OK")
        self.assertEqual(extract_document(doc(x.replace("3293099","3293100")),scope="CFS",anchors=anchors,receipt=R)["status"],"OK")
        self.assertEqual(extract_document(doc(x),scope="CFS",anchors={"prior":{"cash":-16672657300,"adjustments":9467304000}},receipt=R)["status"],"HOLD")


class MaterialityPolicyTest(unittest.TestCase):
    def test_integer_krw_boundaries(self):
        from tools.dna_materiality import limit,within
        for v,expected in [(0,0),(1000000,100),(100000000,10000),(1000000000,100000),(-1000000000,100000)]:
            self.assertEqual(limit(v),expected)
            self.assertTrue(within(v+expected,v))
            self.assertFalse(within(v+expected+1,v))
        self.assertFalse(within(None,1000000000))
        self.assertFalse(within(1.0,1))
        self.assertFalse(within(True,1))

    def test_direct_anchor_limit_and_scope(self):
        x=table("당분기",CUR)
        a=CUR[3]*1000
        r=extract_document(doc(x),scope="CFS",anchors={"current":a+100000},receipt=R)
        self.assertEqual(r["status"],"OK")
        self.assertEqual(r["periods"]["current"]["materiality_checks"]["cash"]["difference_won"],-100000)
        self.assertEqual(extract_document(doc(x),scope="CFS",anchors={"current":a+100001},receipt=R)["status"],"HOLD")
        self.assertEqual(extract_document(doc(x,"25. 현금흐름표 (별도)"),scope="CFS",anchors={"current":a},receipt=R)["status"],"HOLD")

    def test_small_anchor_is_not_flat_100k(self):
        x=table("당분기",(100,20,30,1000),"원")
        self.assertEqual(extract_document(doc(x),scope="CFS",anchors={"current":1001},receipt=R)["status"],"HOLD")

    def test_material_asset_balance_and_sum(self):
        from tools.dna_accounting_proofs import valid_asset_proof
        def a(kind,n):
            return {"kind":kind,"period":"current","title":kind,"file":"r.xml","value":n,
                    "scale":1,"opening":2*n,"closing":n+50000,"movements":[-n],"dep_movement_index":0}
        p={"method":"asset_rollforward_sum","receipt":R,"scope":"CFS","period":"current",
           "dep_won":2000050000,"ppe":a("ppe",1000000000),"rou":a("rou",1000000000)}
        self.assertTrue(valid_asset_proof(p,R,"CFS","current",2000050000))
        p["rou"]["closing"]+=50001
        self.assertFalse(valid_asset_proof(p,R,"CFS","current",2000050000))
