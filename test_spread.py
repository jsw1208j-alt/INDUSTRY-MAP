"""번짐 계산 테스트 (인터넷 없이 돈다)

1) 규칙 사례: 평가단이 찾은 오류가 다시 나오지 않는지
   - VLCC(원유운반선) 수주가 LNG 화물창 보냉재 회사로 번지지 않는다 (품목)
   - 하이브의 일본 회사 인수가 경쟁사 에스엠 '피해'로 번지지 않는다 (경쟁사 규칙: 인수는 제로섬 아님)
   - 단독 보도·기대·늦은 보도는 옆 회사에 방향을 붙이지 않는다 (사실 자격)
   - 거래 크기가 확인 안 된 공급사(TSMC·ASML)는 방향 없이 '연결'만 (비중)
   - 업계 전체에 부는 일은 경쟁사에 같은 방향만
   - 번진 회사의 같은 날 자기 사실이 반대면 번진 방향을 지운다 (직접 증거 우선)
2) 화면(spread.js)과 파이썬(tools/spreadrules.py)의 결과가 같다 (node 가 있을 때)

  python -m unittest test_spread.py
"""
import json
import os
import shutil
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import spreadrules as S  # noqa: E402

RULES = S.load_rules()

GRAPH = {
    "names": {"hyperscalers": ["하이퍼스케일러", "—", "US", ""]},
    "edges": [
        ["kcarbon", "hanwhaocean", "화물창 보냉재", ["ship"]],
        ["dongsung", "hanwhaocean", "화물창 보냉재", ["ship"]],
        ["hwengine", "hanwhaocean", "선박 엔진", ["ship"]],
        ["posco", "hanwhaocean", "후판", ["ship", "steel"]],
        ["tsmc", "skh", "HBM4 베이스 다이 생산", ["hbm"]],
        ["asml", "skh", "EUV 노광장비", ["semi", "hbm"]],
        ["hanmi", "skh", "TC 본더", ["hbm"]],
        ["skh", "hyperscalers", "서버 D램·기업용 SSD", ["hbm"]],
        ["hanmisup", "hanmi", "본더 부품", ["hbm"]],
        ["lscable", "kepco", "해저 케이블", ["power"]],
        ["hyosung", "kepco", "변압기", ["power"]],
        ["sdi", "fordx", "배터리 셀", ["battery"], {"ended": "2025-12"}],
    ],
    "peers": [
        {"ch": "content", "t": "음반·기획", "m": ["hybe", "sm", "jyp"]},
        {"ch": "ship", "t": "대형 조선", "m": ["hanwhaocean", "shi", "hhi"]},
        {"ch": "semi", "t": "메모리", "m": ["skh", "sec", "mu"]},
    ],
}
WEIGHTS = {"pairs": {
    "hwengine>hanwhaocean": {"n": 4, "ratio": 12.0},
    "kcarbon>hanwhaocean": {"n": 2, "ratio": 8.0},
    "hanmi>skh": {"n": 3, "ratio": 30.0},
    "hyosung>kepco": {"n": 1, "ratio": 5.0},
}}
CUST = {"pairs": {"tsmc>skh": {"ratio": 0.5, "show": True}}}


def G(direct=None):
    return S.Graph(GRAPH, rules=RULES, pair=S.pair_fn(WEIGHTS, CUST), direct=direct)


def by_id(rows):
    return {r["id"]: r for r in rows}


def fact(**k):
    f = {"id": "f1", "chain": None, "status": "confirmed", "date": "2026-11-19"}
    f.update(k)
    return f


class Rules(unittest.TestCase):
    def test_vlcc_not_to_lng_insulation(self):
        f = fact(text="한화오션이 오세아니아 선주로부터 VLCC 2척을 3642억원에 수주했다.", kind="order",
                 companies=["hanwhaocean"], impact=[{"co": "hanwhaocean", "dir": "up", "sup": "up"}])
        r = by_id(S.spread(G(), f))
        self.assertNotIn("kcarbon", r)
        self.assertNotIn("dongsung", r)
        self.assertEqual(r["hwengine"]["dir"], "up")          # 엔진은 선종과 상관없이 들어간다 (공시로 확인된 거래)
        self.assertEqual(r["posco"]["dir"], "up")            # 후판: 거래 크기 미확인 → 방향은 붙되 추정
        self.assertTrue(r["posco"].get("est"))
        self.assertNotIn("est", r["hwengine"])               # 공시로 확인된 거래는 확인

    def test_lng_carrier_reaches_insulation(self):
        f = fact(text="한화오션이 LNG운반선 4척을 1조원에 수주했다.", kind="order",
                 companies=["hanwhaocean"], impact=[{"co": "hanwhaocean", "dir": "up", "sup": "up"}])
        r = by_id(S.spread(G(), f))
        self.assertEqual(r["kcarbon"]["dir"], "up")
        self.assertNotIn("est", r["kcarbon"])
        self.assertEqual((r["dongsung"]["dir"], r["dongsung"]["est"]), ("up", True))   # 지도 거래는 있으나 공시 짝 없음 → 추정

    def test_acquisition_not_to_rivals(self):
        f = fact(text="하이브재팬이 일본 엔터사 키홀더 지분 50.1%를 1057억원에 사들인다.", kind="deal",
                 companies=["hybe"], impact=[{"co": "hybe", "dir": "up", "peer": "down"}])
        r = by_id(S.spread(G(), f))
        self.assertNotIn("sm", r)
        self.assertNotIn("jyp", r)

    def test_zero_sum_rival_needs_competition(self):
        base = dict(kind="order", companies=["hanwhaocean"], impact=[{"co": "hanwhaocean", "dir": "up", "peer": "down"}])
        r = by_id(S.spread(G(), fact(text="한화오션이 컨테이너선 6척을 수주했다.", **base)))
        self.assertNotIn("shi", r)
        r = by_id(S.spread(G(), fact(text="한화오션이 삼성중공업을 제치고 캐나다 잠수함 사업자로 선정됐다.", **base)))
        self.assertEqual(r["shi"]["dir"], "down")

    def test_accident_rival_gains(self):
        f = fact(text="삼성중공업 거제조선소에서 화재로 도크 가동이 멈췄다.", kind="accident",
                 companies=["shi"], impact=[{"co": "shi", "dir": "down", "peer": "up"}])
        r = by_id(S.spread(G(), f))
        self.assertEqual(r["hhi"]["dir"], "up")

    def test_sector_wide_same_direction_only(self):
        up_up = fact(text="한중 FTA 후속협상 타결과 한한령 해제 기대로 업종 전반이 올랐다.", kind="policy",
                     companies=["hybe"], impact=[{"co": "hybe", "dir": "up", "peer": "up"}])
        self.assertEqual(by_id(S.spread(G(), up_up))["sm"]["dir"], "up")
        up_down = dict(up_up, impact=[{"co": "hybe", "dir": "up", "peer": "down"}])
        self.assertNotIn("sm", by_id(S.spread(G(), up_down)))

    def test_single_source_holds(self):
        f = fact(text="SK하이닉스 이천 공장은 3년치 물량 주문이 가득 찼다고 밝혔다.", status="single", kind="order",
                 companies=["skh"], impact=[{"co": "skh", "dir": "up", "sup": "up"}])
        rows = S.spread(G(), f)
        r = by_id(rows)
        self.assertEqual(r["skh"]["dir"], "up")
        for x in rows:
            if x["lv"] >= 1:
                self.assertEqual(x["dir"], "")
                self.assertEqual(x["hold"], "single")
        self.assertFalse([x for x in rows if x["lv"] == 2])

    def test_dart_flag_lets_single_spread(self):
        f = fact(text="한미반도체가 SK하이닉스에서 TC 본더를 수주했다.", status="single", dart=True, kind="order",
                 companies=["skh"], impact=[{"co": "skh", "dir": "up", "sup": "up"}])
        self.assertEqual(by_id(S.spread(G(), f))["hanmi"]["dir"], "up")

    def test_expected_and_late_hold(self):
        for extra, why in (({"basis": "expected"}, "expected"), ({"late": True}, "late"), ({"basis": "title"}, "title"),
                           ({"state": "denied"}, "denied"), ({"weak": "leader"}, "weak")):
            f = fact(text="SK하이닉스 HBM 증설 기대", kind="invest", companies=["skh"],
                     impact=[{"co": "skh", "dir": "up", "sup": "up"}], **extra)
            r = by_id(S.spread(G(), f))
            self.assertEqual(r["hanmi"]["dir"], "")
            self.assertEqual(r["hanmi"]["hold"], why)

    def test_unweighted_supplier_link_only(self):
        f = fact(text="SK하이닉스 HBM 매출이 두 배로 늘었다.", kind="earn", companies=["skh"],
                 impact=[{"co": "skh", "dir": "up", "sup": "up"}])
        r = by_id(S.spread(G(), f))
        self.assertEqual(r["hanmi"]["dir"], "up")            # 공시 30%
        self.assertEqual((r["tsmc"]["dir"], r["tsmc"]["est"]), ("up", True))   # 보고서 0.5% < 2% → 추정
        self.assertTrue(r["asml"]["est"])
        self.assertFalse(S.sure(r["asml"]))
        self.assertTrue(S.sure(r["hanmi"]))

    def test_memory_scope(self):
        f = fact(text="SK하이닉스가 낸드 감산을 발표했다.", kind="market", companies=["skh"],
                 impact=[{"co": "skh", "dir": "down", "sup": "down"}])
        r = by_id(S.spread(G(), f))
        self.assertNotIn("hanmi", r)                         # TC 본더는 HBM 품목
        self.assertNotIn("tsmc", r)                          # HBM4 베이스 다이

    def test_grid_scope(self):
        f = fact(text="한전이 해저 케이블 입찰 결과를 발표했다.", kind="order", companies=["kepco"],
                 impact=[{"co": "kepco", "dir": "up", "sup": "up"}])
        r = by_id(S.spread(G(), f))
        self.assertNotIn("hyosung", r)
        self.assertIn("lscable", r)

    def test_level2_needs_confirmed_edges(self):
        f = fact(text="SK하이닉스 HBM 증설 투자 확정", kind="invest", companies=["skh"],
                 impact=[{"co": "skh", "dir": "up", "sup": "up"}])
        rows = S.spread(G(), f)
        self.assertNotIn("hanmisup", by_id(rows))            # hanmisup>hanmi 짝은 확인 안 됨

    def test_direct_evidence_wins(self):
        facts = [
            fact(id="a", text="하이브 호재", kind="accident", companies=["hybe"], impact=[{"co": "hybe", "dir": "down", "peer": "up"}]),
            fact(id="b", text="에스엠 악재", kind="legal", companies=["sm"], impact=[{"co": "sm", "dir": "down"}]),
        ]
        r = by_id(S.spread(G(S.direct_fn(facts)), facts[0]))
        self.assertEqual(r["sm"]["dir"], "")
        self.assertEqual(r["sm"]["conflict"], "down")
        self.assertEqual(r["jyp"]["dir"], "up")

    def test_ended_edge_ignored(self):
        f = fact(text="포드 전기차 판매 급증", kind="market", companies=["fordx"], impact=[{"co": "fordx", "dir": "up", "sup": "up"}])
        self.assertNotIn("sdi", by_id(S.spread(G(), f)))

    def test_bid_only_participants(self):
        # 성수2지구 같은 시공사 선정: 입찰한 회사끼리만 '웃는 쪽·우는 쪽'. 입찰하지 않은 같은 업종 회사는 빠진다
        f = fact(text="성수2지구 시공사 선정", kind="order", companies=["shi", "hhi"], assume=True, peer_only=["shi", "hhi"],
                 impact=[{"co": "shi", "dir": "up", "peer": "down"}])
        r = by_id(S.spread(G(), f))
        self.assertNotIn("hanwhaocean", r)                   # 같은 경쟁 묶음이지만 참가자가 아님
        self.assertEqual(r["hhi"]["lv"], 0)                  # 참가자는 이름이 나온 회사 그대로

    def test_confirmed_beats_estimate(self):
        # 같은 회사에 확인된 호재와 추정 악재가 함께 닿으면 확인된 쪽을 따른다
        g = S.Graph({"names": {}, "edges": [["hwengine", "hanwhaocean", "선박 엔진", ["ship"]]],
                     "peers": [{"ch": "ship", "t": "엔진", "m": ["hwengine", "hhme"]}]}, rules=RULES, pair=S.pair_fn(WEIGHTS, CUST))
        f = fact(text="한화오션 VLCC 2척 수주, HD현대마린엔진 화재", kind="accident", companies=["hanwhaocean", "hhme"],
                 impact=[{"co": "hanwhaocean", "dir": "up", "sup": "up"}, {"co": "hhme", "dir": "down", "peer": "down"}])
        r = by_id(S.spread(g, f))
        self.assertEqual(r["hwengine"]["dir"], "up")
        self.assertNotIn("est", r["hwengine"])

    def test_core_edge_counts_as_confirmed(self):
        g = S.Graph({"names": {}, "edges": [["hanmi", "skh", "TC 본더", ["hbm"], {"core": "https://example.com/src"}]], "peers": []},
                    rules=RULES, pair=lambda s, c: None)
        f = fact(text="SK하이닉스 HBM 증설", kind="invest", companies=["skh"], impact=[{"co": "skh", "dir": "up", "sup": "up"}])
        self.assertTrue(S.sure(by_id(S.spread(g, f))["hanmi"]))

    def test_dart_small_ratio_is_estimate(self):
        """2026-11-28 실사 ②: DART 계약이 있어도 연환산 비중이 strong_ratio 미만이면 '추정' (공시 존재 ≠ 거래 크기)"""
        w = {"pairs": {"hyosung>kepco": {"n": 1, "ratio": 0.4, "dart": True},
                       "lscable>kepco": {"n": 2, "ratio": 6.0, "dart": True}}}
        g = S.Graph(GRAPH, rules=RULES, pair=S.pair_fn(w, {}))
        f = fact(text="한국전력이 송배전망 투자를 늘린다.", kind="invest", companies=["kepco"],
                 impact=[{"co": "kepco", "dir": "up", "sup": "up"}])
        r = by_id(S.spread(g, f))
        self.assertTrue(r["hyosung"].get("est"))
        self.assertNotIn("est", r["lscable"])

    def test_item_unknown_flagged(self):
        """2026-11-28 실사 ③: 거래는 다른 갈래 품목(반도체 본딩)을 갖는데 사실은 그 갈래를 말하지 않음 → 번지되 '품목 미확인'"""
        f = fact(text="SK하이닉스가 HBM 출하를 늘린다.", kind="earnings", companies=["skh"],
                 impact=[{"co": "skh", "dir": "up", "sup": "up"}])
        r = by_id(S.spread(G(), f))
        self.assertEqual(r["hanmi"]["dir"], "up")
        self.assertTrue(any(w.get("iu") for w in r["hanmi"]["why"]))
        g = by_id(S.spread(G(), fact(text="SK하이닉스 3분기 실적 개선", kind="earnings", companies=["skh"],
                                     impact=[{"co": "skh", "dir": "up", "sup": "up"}])))
        self.assertFalse(any(w.get("iu") for w in g["hanmi"]["why"]))       # 품목을 말하지 않는 회사 전체 소식은 표시 없음

    def test_no_rules_is_legacy(self):
        g = S.Graph(GRAPH)
        f = fact(text="한화오션 VLCC 수주", status="single", kind="deal", companies=["hanwhaocean"],
                 impact=[{"co": "hanwhaocean", "dir": "up", "sup": "up", "peer": "down"}])
        r = by_id(S.spread(g, f))
        self.assertEqual(r["kcarbon"]["dir"], "up")
        self.assertEqual(r["shi"]["dir"], "down")


NODE_RUN = r"""
const fs = require('fs'); require(process.argv[1] + '/spread.js');
const inp = JSON.parse(fs.readFileSync(0, 'utf8')); const S = globalThis.SPREAD;
const wp = (inp.weights.pairs || {}), cp = (inp.cust.pairs || {});
function pair(s, c) { const k = s + '>' + c; let p = wp[k], q = cp[k]; q = q && (q.show || q.aff) ? q : null;
  if (!p && !q) return null; const dart = !!(p && p.n); return { dart: dart, ratio: Math.max(dart ? p.ratio || 0 : 0, q ? q.ratio || 0 : 0) }; }
const names = inp.graph.names || {};
const G = S.build(inp.graph.edges, inp.graph.peers || [], id => !!names[id] && names[id][1] === '—',
  { rules: inp.rules, pair: pair, direct: S.directFn(inp.facts), groups: inp.graph.groups || {} });
process.stdout.write(JSON.stringify(inp.facts.map(f => S.spread(G, f))));
"""


def py_all(graph, weights, cust, facts):
    g = S.Graph(graph, rules=RULES, pair=S.pair_fn(weights, cust), direct=S.direct_fn(facts))
    return [S.spread(g, f) for f in facts]


def node_all(graph, weights, cust, facts):
    inp = json.dumps({"graph": graph, "weights": weights, "cust": cust, "facts": facts, "rules": RULES}, ensure_ascii=False)
    out = subprocess.run(["node", "-e", NODE_RUN, ROOT], input=inp.encode("utf-8"), capture_output=True, check=True)
    return json.loads(out.stdout.decode("utf-8"))


def norm(rows):
    # 같은 단계 안의 순서는 둘 다 넣은 순서라 그대로 비교한다
    return json.loads(json.dumps(rows, sort_keys=True))


@unittest.skipUnless(shutil.which("node"), "node 없음")
class Parity(unittest.TestCase):
    def test_synthetic(self):
        facts = [
            fact(id="v", text="한화오션 VLCC 2척 수주", kind="order", companies=["hanwhaocean"],
                 impact=[{"co": "hanwhaocean", "dir": "up", "sup": "up", "peer": "down"}]),
            fact(id="h", text="하이브 인수", kind="deal", companies=["hybe"], impact=[{"co": "hybe", "dir": "up", "peer": "down"}]),
            fact(id="s", text="SK하이닉스 HBM 3년치", status="single", kind="order", companies=["skh"],
                 impact=[{"co": "skh", "dir": "up", "sup": "up", "cust": "up"}]),
            fact(id="k", text="SK하이닉스 HBM 증설", kind="invest", companies=["skh", "hanmi"],
                 impact=[{"co": "skh", "dir": "up", "sup": "up", "cust": "down"}]),
            fact(id="w", text="삼성중공업 화재", kind="accident", companies=["shi"], impact=[{"co": "shi", "dir": "down", "peer": "up"}]),
            fact(id="x", text="한화오션 파업", kind="labor", companies=["hanwhaocean"], impact=[{"co": "hanwhaocean", "dir": "down", "peer": "up", "sup": "down"}]),
        ]
        self.assertEqual(norm(py_all(GRAPH, WEIGHTS, CUST, facts)), norm(node_all(GRAPH, WEIGHTS, CUST, facts)))

    def test_groups(self):
        """묶음 고객군: 마이크로소프트 사실이 '하이퍼스케일러'에 납품하는 회사로 번진다 (방향 추정). 공급사 쪽 사실은 묶음 칸 그대로"""
        graph = {"names": {"msft": ["마이크로소프트", "MSFT", "US", ""], "googl": ["알파벳", "GOOGL", "US", ""],
                           "hyperscalers": ["하이퍼스케일러", "—", "GL", ""], "skh": ["SK하이닉스", "000660", "KR", ""],
                           "iljin": ["일진전기", "103590", "KR", ""]},
                 "edges": [["skh", "hyperscalers", "서버 D램", ["hbm"], {"t": "trade"}],
                           ["iljin", "hyperscalers", "데이터센터용 초고압 변압기", ["power"], {"t": "trade"}],
                           ["skh", "msft", "HBM", ["hbm"], {"t": "trade"}]],
                 "peers": [], "groups": {"hyperscalers": ["msft", "googl"]}}
        facts = [fact(id="m", text="마이크로소프트 데이터센터 투자 확대", kind="invest", companies=["msft"],
                      impact=[{"co": "msft", "dir": "up", "sup": "up"}]),
                 fact(id="s", text="SK하이닉스 감산", kind="market", companies=["skh"],
                      impact=[{"co": "skh", "dir": "down", "cust": "down"}])]
        py = py_all(graph, {}, {}, facts)
        self.assertEqual(norm(py), norm(node_all(graph, {}, {}, facts)))
        m = {r["id"]: r for r in py[0]}
        self.assertEqual(m["iljin"]["dir"], "up")
        self.assertTrue(m["iljin"].get("est"))
        self.assertIn("skh", m)
        s = {r["id"] for r in py[1]}
        self.assertNotIn("googl", s)                         # 공급사 쪽 사실은 묶음 안 회사로 퍼지지 않는다

    def test_item_scopes_v3(self):
        """version 3 품목: 반도체 장비·방산·제약. 새 공장 사실은 장비 품목으로 가르지 않는다"""
        graph = {"names": {"skh": ["SK하이닉스", "000660", "KR", ""], "asml": ["ASML", "ASML", "NL", ""], "nextin": ["넥스틴", "348210", "KR", ""],
                           "hanwhaaero": ["한화에어로스페이스", "012450", "KR", ""], "snt": ["SNT다이내믹스", "003570", "KR", ""],
                           "i3": ["아이쓰리시스템", "214430", "KR", ""], "lly": ["일라이릴리", "LLY", "US", ""],
                           "pep": ["펩타이드사", "P", "US", ""], "cmo": ["위탁사", "C", "US", ""]},
                 "edges": [["asml", "skh", "EUV 노광장비", ["semi"], {"t": "trade"}],
                           ["nextin", "skh", "웨이퍼 패턴 검사장비", ["semi"], {"t": "trade"}],
                           ["snt", "hanwhaaero", "K9 자주포 변속기", ["defense"], {"t": "trade"}],
                           ["i3", "hanwhaaero", "적외선 영상센서(유도무기)", ["defense"], {"t": "trade"}],
                           ["pep", "lly", "GLP-1 펩타이드 원료", ["pharma"], {"t": "trade"}],
                           ["cmo", "lly", "항체 위탁생산", ["pharma"], {"t": "trade"}]],
                 "peers": []}
        facts = [fact(id="e", text="SK하이닉스가 EUV 노광장비를 추가로 들인다", kind="invest", companies=["skh"],
                      impact=[{"co": "skh", "dir": "up", "sup": "up"}]),
                 fact(id="f", text="SK하이닉스가 용인 팹 1기 착공, EUV 등 장비 발주", kind="invest", companies=["skh"],
                      impact=[{"co": "skh", "dir": "up", "sup": "up"}]),
                 fact(id="k", text="한화에어로스페이스 K9 자주포 수출 계약", kind="order", companies=["hanwhaaero"],
                      impact=[{"co": "hanwhaaero", "dir": "up", "sup": "up"}]),
                 fact(id="g", text="일라이릴리 GLP-1 비만약 판매 급증", kind="earnings", companies=["lly"],
                      impact=[{"co": "lly", "dir": "up", "sup": "up"}])]
        py = py_all(graph, {}, {}, facts)
        self.assertEqual(norm(py), norm(node_all(graph, {}, {}, facts)))
        ids = [{r["id"] for r in rows if r["lv"] == 1} for rows in py]
        self.assertEqual(ids[0], {"asml"})                   # EUV 사실 → 검사장비 회사는 빠진다
        self.assertEqual(ids[1], {"asml", "nextin"})         # 새 팹은 모든 장비
        self.assertEqual(ids[2], {"snt"})                    # 자주포 → 유도무기 부품은 빠진다
        self.assertEqual(ids[3], {"pep"})                    # GLP-1 → 항체 위탁생산은 빠진다

    def test_audit_cases(self):
        """실사 ②③ 사례가 화면과 파이썬에서 같게 나온다"""
        w = {"pairs": {"hyosung>kepco": {"n": 1, "ratio": 0.4, "dart": True}, "hanmi>skh": {"n": 3, "ratio": 30.0, "dart": True}}}
        facts = [fact(id="d", text="한국전력이 송배전망 투자를 늘린다.", kind="invest", companies=["kepco"],
                      impact=[{"co": "kepco", "dir": "up", "sup": "up"}]),
                 fact(id="u", text="SK하이닉스가 HBM 출하를 늘린다.", kind="earnings", companies=["skh"],
                      impact=[{"co": "skh", "dir": "up", "sup": "up"}])]
        py = py_all(GRAPH, w, {}, facts)
        self.assertEqual(norm(py), norm(node_all(GRAPH, w, {}, facts)))
        self.assertTrue({r["id"]: r for r in py[0]}["hyosung"].get("est"))
        self.assertTrue(any(w.get("iu") for w in {r["id"]: r for r in py[1]}["hanmi"]["why"]))

    def test_real_data(self):
        """저장소에 있는 지도·비중·사실 전부로 맞춰 본다"""
        def load(p, d=None):
            try:
                with open(os.path.join(ROOT, p), encoding="utf-8") as fh:
                    return json.load(fh)
            except (FileNotFoundError, ValueError):
                return d
        graph = load("data/graph.json")
        if not graph:
            self.skipTest("graph.json 없음")
        facts = []
        for src in ("data/digest.json", "data/digest_month.json"):
            for ch, fs in ((load(src, {}) or {}).get("chains") or {}).items():
                for f in fs:
                    facts.append(dict(f, chain=ch))
        w, c = load("data/weights.json", {}), load("data/customers.json", {})
        self.assertEqual(norm(py_all(graph, w, c, facts)), norm(node_all(graph, w, c, facts)))


if __name__ == "__main__":
    unittest.main()
