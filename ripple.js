// 연쇄 카드의 1·2·3차 경로 고르기. spread.js 의 번짐 결과(0·1단계)를 받아, 경로 단위로 점수를 매기고 단계마다 정원만 앞에 보인다.
// 나머지는 지우지 않고 '더보기'로 접는다. 화면(v2.html)이 쓴다. node 로도 돈다 (test_ripple.py).
//
// 왜: 허브 회사(삼성전자·현대차·TSMC) 사실 하나가 1단계에서 20~30곳으로 번져 화면이 난잡했고, 2단계는 거의 안 나왔다.
//
// 경로 점수 = 선마다 (근거 등급 × 비중) 의 곱 × 단계 감쇠. 공식으로 '오를 확률'을 만드는 게 아니라, 관련이 큰 순서로 줄 세우는 것.
//   근거 등급 (data/edge_evidence.json g): A 공시·정기보고서 1.0 · B 출처 링크 0.75 · C 근거 미첨부 0.4 · 경쟁사(선 없음) 0.35
//   비중: 번진 회사 쪽에서 본 이 거래의 무게. 공급사 = 매출 중 그 고객 비중(sr), 고객사 = 매입 중 그 공급사 비중(cr).
//         20%+ 1.0 · 10~20% 0.85 · 5~10% 0.7 · 2~5% 0.55 · 2% 미만 0.4 · 모름 0.3 (숫자를 지어내지 않는다 — 모르면 낮게)
//   추정(est: 거래 크기 미확인)은 × 0.8
// 2·3차로 올라가는 문(이 문을 못 지나면 경로가 끊긴다)
//   ① 방향 일관: 1차가 공급사(위쪽)면 계속 위쪽(공급사의 공급사), 고객사(아래쪽)면 계속 아래쪽. 경쟁사에서는 더 안 간다.
//   ② 품목: 사실 문장의 품목과 거래 품목이 같은 갈래에서 어긋나면 막는다 (spread.js 와 같은 규칙)
//   ③ 산업 지도: 사건의 산업을 경로 끝까지 들고 간다. 1차 선이 사건 산업 지도에 있으면 2·3차도 그 산업 안에서만,
//      아니면 1차 선의 산업 안에서만 (현대차 실적 → 엔비디아(차량용 칩) → SK하이닉스(HBM) 같은 산업 건너뛰기를 막는다)
//   ④ 근거: 근거 없는 선(C)도 이어 주되 점수를 크게 깎고 '근거 약함'으로 표시한다. 그래서 같은 단계에서는 근거 있는 경로가 늘 앞선다.
//      (처음에는 2차를 A·B 선만 허용했는데, 근거가 붙은 선이 1,643개 중 248개뿐이라 사실 540건 중 2차가 나오는 게 4건, 3차는 0건이었다.)
//   ⑤ 묶음 칸(정부·고객군)은 거치지 않는다. 끝난 거래는 쓰지 않는다.
// 정원: 1차 5 · 2차 4 · 3차 3. 기준 미달이면 비워 둔다 (억지로 채우지 않는다).
(function (root) {
  "use strict";

  var GW = { A: 1, B: 0.75, C: 0.4 };
  var PEER_W = 0.35;
  var DECAY = { 1: 1, 2: 0.8, 3: 0.65 };
  var QUOTA = { 1: 5, 2: 4, 3: 3 };
  var MIN = { 1: 0, 2: 0.008, 3: 0.0008 };   // 근거·비중을 모르는 선을 두 번 거친 경로까지는 남는다. 그보다 약하면 버린다
  var MAX_PARENTS = 8;                     // 2·3차는 앞 단계 상위 몇 곳에서만 넓힌다 (허브에서 폭발하지 않게)
  var TODAY = new Date().toISOString().slice(0, 7);

  function shareW(v) {
    if (v == null || !(v > 0)) return 0.3;
    return v >= 20 ? 1 : v >= 10 ? 0.85 : v >= 5 ? 0.7 : v >= 2 ? 0.55 : 0.4;
  }
  function edgeChains(G, key) {                            // "공급사>고객사" 선의 산업 지도 목록
    if (!G || !key) return null;
    var ab = key.split(">"), out = null;
    ((G.outs && G.outs[ab[0]]) || []).forEach(function (e) { if (e[1] === ab[1] && !out) out = [].concat(e[3] || []); });
    return out;
  }
  // 경로가 들고 가는 산업: 앞 산업과 겹치는 부분 (겹치는 게 없으면 앞 산업 그대로)
  function active(chs, prev) {
    if (!chs || !chs.length) return prev && prev.length ? prev : null;
    if (!prev || !prev.length) return chs;
    var both = chs.filter(function (c) { return prev.indexOf(c) >= 0; });
    return both.length ? both : chs;
  }
  function evOf(ev, key) { return (ev && ev[key]) || { g: "C" }; }
  function inter(a, b) {
    if (!a || !b || !a.length || !b.length) return true;     // 산업 표시가 없으면 막지 않는다
    for (var i = 0; i < a.length; i++) if (b.indexOf(a[i]) >= 0) return true;
    return false;
  }

  // 1차 한 줄의 점수와 근거 (spread.js 결과 r 을 받는다)
  function scoreLv1(r, ev, expo) {
    var w = r.why[0], rel = String(w.rel).replace(/\d$/, "");
    var key = rel === "sup" ? r.id + ">" + w.via : rel === "cust" ? w.via + ">" + r.id : "";
    var e = key ? evOf(ev, key) : null;
    var g = e ? e.g : "";
    var share = null;
    if (expo) { var x = expo(r); if (x && x.v > 0) share = x.v; }
    if (share == null && e) share = rel === "sup" ? e.sr : rel === "cust" ? e.cr : null;
    var s = (rel === "peer" ? PEER_W : GW[g] || GW.C) * shareW(share) * (r.est ? 0.8 : 1);
    return { score: s, grade: g || "", share: share, rel: rel, key: key };
  }

  // edges 목록에서 (위쪽이면 ins, 아래쪽이면 outs) 다음 회사 후보
  function nextEdges(G, node, up) {
    var list = (up ? G.ins[node] : G.outs[node]) || [];
    var out = [], seen = {};
    list.forEach(function (e) {
      var m = e[4] || {};
      if (m.grp) return;                                     // 묶음 고객군을 거쳐 붙은 선은 2차부터 쓰지 않는다
      if (m.ended || (m.until && m.until < TODAY)) return;
      if (root.SPREAD.relType(e[2], m) !== "trade") return;
      var o = up ? e[0] : e[1];
      if (seen[o]) return;
      seen[o] = 1;
      out.push({ id: o, label: e[2], chains: [].concat(e[3] || []), key: e[0] + ">" + e[1] });
    });
    return out;
  }

  // ctx: { ev: edge_evidence.edges, expo(r) → {v, t} | null, cases: data/cases.json, quota, spread: 미리 계산한 SPREAD.spread 결과 }
  function ripple(G, fact, ctx) {
    ctx = ctx || {};
    var SP = root.SPREAD;
    var base = ctx.spread || (G ? SP.spread(G, fact) : []);
    var ev = ctx.ev || {}, quota = ctx.quota || QUOTA;
    var isEnt = (G && G.isEnt) || function () { return false; };
    var lv0 = base.filter(function (r) { return r.lv === 0; });
    var links = base.filter(function (r) { return r.lv === 1 && !r.dir; });
    var taken = {};
    lv0.forEach(function (r) { taken[r.id] = 0; });

    // 1차: spread.js 가 방향을 붙인 곳만 (사실 자격·품목·직접 증거 규칙은 거기서 이미 거쳤다)
    var t1 = base.filter(function (r) { return r.lv === 1 && r.dir && !isEnt(r.id); }).map(function (r) {
      var s = scoreLv1(r, ev, ctx.expo);
      return Object.assign({}, r, { score: s.score, grade: s.grade, share: s.share, path: [r.why[0].via, r.id], rel1: s.rel,
        chains: active(edgeChains(G, s.key), fact.chain ? [fact.chain] : null) });
    });
    t1.sort(function (a, b) { return b.score - a.score || (a.est ? 1 : 0) - (b.est ? 1 : 0); });
    t1.forEach(function (r) { taken[r.id] = 1; });

    // 2·3차: 경로를 이어 붙인다
    var tiers = { 1: t1, 2: [], 3: [] };
    if (G && !ctx.noExtend) {
      [2, 3].forEach(function (lv) {
        var parents = tiers[lv - 1].filter(function (p) { return p.rel1 === "sup" || p.rel1 === "cust"; }).slice(0, MAX_PARENTS);
        var best = {};
        parents.forEach(function (p) {
          if (isEnt(p.id)) return;
          var up = p.rel1 === "sup";
          var pchains = p.chains || null;
          nextEdges(G, p.id, up).forEach(function (x) {
            if (Object.prototype.hasOwnProperty.call(taken, x.id) || isEnt(x.id)) return;   // 이미 더 가까운 단계에 있음
            if (p.path.indexOf(x.id) >= 0) return;
            if (!SP.itemOK(G, fact, x.label)) return;                                      // ② 품목
            if (pchains && !inter(x.chains, pchains)) return;                              // ③ 같은 산업 지도
            var e = evOf(ev, x.key);
            var share = up ? e.sr : e.cr;
            var s = p.score * (GW[e.g] || GW.C) * shareW(share) * DECAY[lv];
            if (s < (MIN[lv] || 0)) return;
            var cur = best[x.id];
            if (cur && cur.score >= s) return;
            best[x.id] = {
              id: x.id, dir: p.dir, lv: lv, est: p.est || e.g === "C" ? true : undefined,
              why: [{ via: p.id, rel: (up ? "sup" : "cust") + lv, label: x.label, dir: p.dir }],
              score: s, grade: e.g, share: share != null ? share : null, weak: e.g === "C" ? true : undefined,
              path: p.path.concat([x.id]), rel1: p.rel1, chains: active(x.chains, pchains)
            };
          });
        });
        var list = Object.keys(best).map(function (k) { return best[k]; });
        list.sort(function (a, b) { return b.score - a.score; });
        list.forEach(function (r) { taken[r.id] = lv; });
        tiers[lv] = list;
      });
    }
    var shown = {}, more = [];
    [1, 2, 3].forEach(function (lv) {
      var q = quota[lv] == null ? QUOTA[lv] : quota[lv];
      shown[lv] = tiers[lv].slice(0, q);
      more = more.concat(tiers[lv].slice(q));
    });
    return {
      lv0: lv0, tiers: shown, all: tiers, more: more, links: links,
      counts: { 1: tiers[1].length, 2: tiers[2].length, 3: tiers[3].length, more: more.length, links: links.length },
      cases: caseNote(ctx.cases)
    };
  }

  // 단계별 '닮은 과거' 요약 (data/cases.json): 수주 공시 뒤 그 단계 회사들의 20거래일 지수 대비 결과
  function caseNote(cs) {
    if (!cs || !cs.groups) return null;
    var out = {};
    [1, 2, 3].forEach(function (lv) {
      var g = cs.groups["h" + lv];
      if (!g || !g.n) return;
      var size = {};
      ["s", "m", "l"].forEach(function (k) {                  // 수주 크기(매출 대비 <5%, 5~20%, 20%+)별 같은 단계
        var x = cs.groups["h" + lv + "|" + k];
        if (x && x.n) size[k] = { n: x.n, mean: x.mean, med: x.med, v: x.v };
      });
      out[lv] = { n: g.n, med: g.med, mean: g.mean, hit: g.hit, v: g.v, text: (cs.text && cs.text.v && cs.text.v[g.v]) || "",
        half: g.lag ? g.lag.half : null, pre: g.pre || null, size: size };
    });
    out.base = cs.base || null;
    out.horizon = cs.horizon || 20;
    return out;
  }

  // 경로를 사람이 읽는 한 줄로: "SK하이닉스 → 한미반도체(TC 본더) → ○○(본더 부품)"
  function pathText(r, nameOf) {
    var p = r.path || [], w = r.why && r.why[0];
    return p.map(function (id, i) {
      var n = nameOf ? nameOf(id) || id : id;
      return i === p.length - 1 && w && w.label ? n + "(" + w.label + ")" : n;
    }).join(" → ");
  }

  root.RIPPLE = { ripple: ripple, pathText: pathText, caseNote: caseNote, QUOTA: QUOTA, GW: GW, shareW: shareW };
})(typeof window !== "undefined" ? window : globalThis);
