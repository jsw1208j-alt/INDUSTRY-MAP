"""1·2·3차 경로 고르기(ripple.js) 테스트 (node 가 있을 때만 돈다, 인터넷 없이)

  - 1차는 근거 등급 × 비중 순서, 정원 밖은 more 로 접힌다 (지우지 않는다)
  - 2·3차는 방향이 이어진다 (공급사 → 공급사의 공급사), 고객사 쪽으로 꺾지 않는다
  - 품목이 어긋나는 선(HBM 사실에 D램 선)은 2차로 못 간다
  - 산업 지도를 건너뛰지 않는다 (현대차 → 엔비디아(차량용 칩) → SK하이닉스(HBM) 막음)
  - 지분·묶음 칸(정부·고객군)은 거치지 않는다
  - 근거 없는 선은 '근거 약함'으로 표시되고 근거 있는 경로보다 뒤에 선다

  python -m unittest test_ripple.py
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

NODE = shutil.which("node")

GRAPH = {
    "names": {"hyperscalers": ["하이퍼스케일러", "—", "US", ""], "gov": ["정부", "—", "KR", ""]},
    "edges": [
        ["hanmi", "skh", "TC 본더", ["hbm"]],
        ["isc", "skh", "테스트 소켓", ["hbm"]],
        ["tsmc", "skh", "HBM4 베이스 다이 생산", ["hbm"]],
        ["d1", "skh", "D램 웨이퍼 장비", ["hbm"]],
        ["e1", "skh", "HBM 검사 장비", ["hbm"]],
        ["e2", "skh", "HBM 세정", ["hbm"]],
        ["partA", "hanmi", "본더 부품", ["hbm"]],
        ["partC", "hanmi", "본더 모터", ["hbm"]],
        ["dramsup", "hanmi", "D램 모듈", ["hbm"]],
        ["deep", "partA", "정밀 가공", ["hbm"]],
        ["holder", "hanmi", "최대주주 지분", ["hbm"], {"t": "stake"}],
        ["gov", "hanmi", "보조금", ["hbm"]],
        ["skh", "custX", "HBM", ["hbm"]],
        ["nvda", "hmc", "차량용 칩", ["auto", "ai-chip"]],
        ["skh2", "nvda", "HBM3E", ["ai-chip"]],
        ["tire", "hmc", "타이어", ["auto"]],
        ["rubber", "tire", "합성고무", ["auto"]],
    ],
    "peers": [],
}
EV = {"hanmi>skh": {"g": "A", "sr": 40}, "isc>skh": {"g": "A", "sr": 3}, "partA>hanmi": {"g": "A", "sr": 30},
      "tire>hmc": {"g": "A", "sr": 25}, "nvda>hmc": {"g": "B", "sr": 1}}

FACT_HBM = {"id": "f1", "chain": "hbm", "companies": ["skh"], "status": "confirmed", "text": "SK하이닉스가 HBM 생산능력을 늘린다",
            "impact": [{"co": "skh", "dir": "up", "sup": "up"}]}
FACT_CAR = {"id": "f2", "chain": "auto", "companies": ["hmc"], "status": "confirmed", "text": "현대차 미국 판매가 늘었다",
            "impact": [{"co": "hmc", "dir": "up", "sup": "up"}]}

JS = r"""
const path = require('path');
require(path.join(process.argv[1], 'spread.js'));
require(path.join(process.argv[1], 'ripple.js'));
const inp = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const g = inp.graph;
const edges = g.edges.map(e => [e[0], e[1], e[2], e[3], e[4] || {}]);
const G = SPREAD.build(edges, g.peers, id => !!g.names[id] && g.names[id][1] === '—', { rules: inp.rules, pair: () => ({ dart: true, ratio: 10 }) });
const out = {};
for (const f of inp.facts) {
  const r = RIPPLE.ripple(G, f, { ev: inp.ev, quota: inp.quota });
  out[f.id] = { t: [1, 2, 3].map(l => r.tiers[l].map(x => ({ id: x.id, path: x.path, weak: !!x.weak, score: x.score, dir: x.dir }))), more: r.more.map(x => x.id), counts: r.counts };
}
process.stdout.write(JSON.stringify(out));
"""


def run(facts, quota=None):
    inp = {"graph": GRAPH, "rules": S.load_rules(), "ev": EV, "facts": facts, "quota": quota or {"1": 2, "2": 4, "3": 3}}
    p = subprocess.run([NODE, "-e", JS, ROOT], input=json.dumps(inp), capture_output=True, text=True, check=True)
    return json.loads(p.stdout)


@unittest.skipUnless(NODE, "node 없음")
class Ripple(unittest.TestCase):
    def test_lv1_order_and_quota(self):
        r = run([FACT_HBM])["f1"]
        ids1 = [x["id"] for x in r["t"][0]]
        self.assertEqual(ids1[0], "hanmi")                 # A 등급·비중 40% 가 맨 앞
        self.assertEqual(len(ids1), 2)                     # 정원 2
        self.assertTrue(r["more"])                         # 나머지는 접힌다 (지우지 않음)
        self.assertGreaterEqual(r["counts"]["1"], 4)

    def test_lv2_direction_item_and_type(self):
        r = run([FACT_HBM])["f1"]
        ids2 = [x["id"] for x in r["t"][1]]
        self.assertIn("partA", ids2)
        self.assertNotIn("dramsup", ids2)                  # 품목 어긋남 (HBM 사실에 D램 선)
        self.assertNotIn("holder", ids2)                   # 지분은 거래가 아님
        self.assertNotIn("gov", ids2)                      # 묶음 칸
        self.assertNotIn("custX", ids2)                    # 공급사 방향에서 고객사로 꺾지 않음
        a = next(x for x in r["t"][1] if x["id"] == "partA")
        self.assertEqual(a["path"], ["skh", "hanmi", "partA"])
        self.assertEqual(a["dir"], "up")

    def test_weak_edges_rank_behind(self):
        r = run([FACT_HBM])["f1"]
        lv2 = r["t"][1]
        self.assertFalse(lv2[0]["weak"])                   # 근거 있는 경로가 먼저
        self.assertTrue(any(x["weak"] for x in lv2))       # 근거 없는 경로도 '근거 약함'으로 남는다
        ids3 = [x["id"] for x in r["t"][2]]
        self.assertIn("deep", ids3)

    def test_no_industry_jump(self):
        r = run([FACT_CAR])["f2"]
        ids2 = [x["id"] for x in r["t"][1]]
        self.assertIn("rubber", ids2)
        self.assertNotIn("skh2", ids2)                     # 자동차 사건이 AI 칩 지도로 건너가지 않는다


if __name__ == "__main__":
    unittest.main()
