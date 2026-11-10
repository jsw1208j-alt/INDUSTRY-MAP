// 공급망으로 번지는 영향 계산. 개인판 2의 요약(v2.html)과 지도(map2.html)가 같이 쓴다.
//
// 사실(fact)에는 Claude 가 붙인 호재·악재 표시가 있다 (digest.py 가 형식을 검사한다):
//   impact: [{ co: 종목 id, dir: "up"|"down"|"mixed", sup: 공급사에 주는 영향, cust: 고객사에 주는 영향, peer: 경쟁사에 주는 영향 }]
// 여기서는 그 표시를 공급망 지도의 거래 관계·경쟁 묶음에 얹어, 기사에 이름이 없는 회사까지 번지는 곳을 계산한다.
//   0단계: 기사에 이름이 나온 회사 (표시가 없으면 방향 없이 '언급')
//   1단계: 그 회사의 공급사·고객사·경쟁사
//   2단계: 1단계 공급사의 공급사, 1단계 고객사의 고객사 (같은 산업 지도 안의 거래만. 약한 연결)
// 지도의 거래 관계에는 매출 비중이 없다. 그래서 '번질 수 있는 곳'이지 영향의 크기는 알 수 없다.
(function (root) {
  "use strict";

  // 관계 설명(품목)으로 거래·지분·기술·자금을 가른다. 번지는 계산에는 거래만 쓴다.
  var RX_MONEY = /대금|요금|수수료|회사채|채권|자금|구독|광고비|약가|이자|비용|결정|배당/;
  var RX_STAKE = /최대주주|주주|지분|자회사|계열|투자|인수/;
  var RX_TECH = /라이선스|기술|옵션|IP|협력|공동|합작|협약|컨소시엄|의향서/;
  function relType(w) {
    w = w || "";
    if (RX_MONEY.test(w)) return "money";
    if (RX_STAKE.test(w)) return "stake";
    if (RX_TECH.test(w)) return "tech";
    return "trade";
  }

  var NOT_RIVALS = /돈을 댄|투자한/;

  // edges: [[공급하는 쪽, 받는 쪽, 품목, [산업 id...]]], peers: [{ch, t, m: [id...]}], isEnt(id): 기업이 아닌 정부·시장·고객군인가
  function build(edges, peers, isEnt) {
    var G = { ins: {}, outs: {}, peersOf: {}, isEnt: isEnt || function () { return false; } };
    (edges || []).forEach(function (e) {
      (G.outs[e[0]] = G.outs[e[0]] || []).push(e);
      (G.ins[e[1]] = G.ins[e[1]] || []).push(e);
    });
    (peers || []).forEach(function (p) {
      if (NOT_RIVALS.test(p.t || "")) return;         // 같은 일을 하는 회사가 아니라 같은 곳에 투자한 회사 묶음은 경쟁사로 보지 않는다
      (p.m || []).forEach(function (id) { (G.peersOf[id] = G.peersOf[id] || []).push(p); });
    });
    return G;
  }

  function inChain(e, chain) { return [].concat(e[3] || []).indexOf(chain) >= 0; }

  // 거래 상대. strict 이면 그 산업 지도 안의 거래만, 아니면 그 산업 거래가 없을 때 전체 거래로 넓힌다.
  function pick(list, idx, chain, strict) {
    var typed = (list || []).filter(function (e) { return relType(e[2]) === "trade"; });
    var use = chain ? typed.filter(function (e) { return inChain(e, chain); }) : typed;
    if (!use.length && !strict) use = typed;
    var seen = {}, out = [];
    use.forEach(function (e) {
      var o = e[idx];
      if (seen[o]) return;
      seen[o] = 1;
      out.push({ id: o, label: e[2] });
    });
    return out;
  }
  function partners(G, co, chain, strict) {
    return { sup: pick(G.ins[co], 0, chain, strict), cust: pick(G.outs[co], 1, chain, strict) };
  }
  function rivals(G, co, chain) {
    var groups = G.peersOf[co] || [];
    var use = chain ? groups.filter(function (p) { return p.ch === chain; }) : groups;
    if (!use.length) use = groups;
    var seen = {}, out = [];
    seen[co] = 1;
    use.forEach(function (p) {
      p.m.forEach(function (id) {
        if (seen[id]) return;
        seen[id] = 1;
        out.push({ id: id, label: p.t });
      });
    });
    return out;
  }

  // 한 회사의 주변: { 상대 id: "cust"(그 회사의 고객사) | "sup"(공급사) | "peer"(경쟁사) }. 산업을 가리지 않는다.
  function around(G, co) {
    var out = {}, p = partners(G, co, null, false);
    rivals(G, co, null).forEach(function (x) { out[x.id] = "peer"; });
    p.sup.forEach(function (x) { if (x.id !== co) out[x.id] = "sup"; });
    p.cust.forEach(function (x) { if (x.id !== co) out[x.id] = "cust"; });
    return out;
  }

  // 사실 하나가 번지는 곳. [{ id, dir: "up"|"down"|"mixed"|"", lv: 0|1|2, why: [{ via, rel, label, dir }] }]
  //   rel: "sup"(via 의 공급사) "cust"(via 의 고객사) "peer"(via 의 경쟁사) "sup2" "cust2"(한 다리 더)
  function spread(G, fact) {
    var res = {}, order = [], chain = fact.chain || null;
    function put(id, dir, lv, via, rel, label) {
      var r = res[id];
      if (r && r.lv === 0) return;                    // 기사에 이름이 나온 회사는 직접 표시를 따른다
      if (!r) { r = res[id] = { id: id, dir: dir, lv: lv, why: [] }; order.push(r); }
      else {
        if (lv < r.lv) r.lv = lv;
        if (r.dir !== dir) r.dir = "mixed";
      }
      r.why.push({ via: via, rel: rel, label: label || "", dir: dir });
    }
    var marks = {};
    (fact.impact || []).forEach(function (e) { marks[e.co] = e; });
    (fact.companies || []).forEach(function (id) {
      if (res[id]) return;
      res[id] = { id: id, dir: marks[id] ? marks[id].dir : "", lv: 0, why: [] };
      order.push(res[id]);
    });
    (fact.impact || []).forEach(function (e) {
      if (!res[e.co]) return;
      if (e.sup || e.cust) {
        var p = partners(G, e.co, chain, false);
        if (e.sup) p.sup.forEach(function (x) { put(x.id, e.sup, 1, e.co, "sup", x.label); });
        if (e.cust) p.cust.forEach(function (x) { put(x.id, e.cust, 1, e.co, "cust", x.label); });
      }
      if (e.peer) rivals(G, e.co, chain).forEach(function (x) { put(x.id, e.peer, 1, e.co, "peer", x.label); });
    });
    order.filter(function (r) { return r.lv === 1; }).forEach(function (r) {
      if (G.isEnt(r.id)) return;                      // 고객군·정부를 거쳐서는 더 번지지 않는다
      var seen = {};
      r.why.slice().forEach(function (w) {
        if (w.rel !== "sup" && w.rel !== "cust") return;
        if (seen[w.rel + w.dir]) return;
        seen[w.rel + w.dir] = 1;
        var p = partners(G, r.id, chain, true);
        (w.rel === "sup" ? p.sup : p.cust).forEach(function (x) { put(x.id, w.dir, 2, r.id, w.rel + "2", x.label); });
      });
    });
    return order.sort(function (a, b) { return a.lv - b.lv; });
  }

  var REL_TEXT = { sup: "공급사", cust: "고객사", peer: "경쟁사", sup2: "공급사", cust2: "고객사" };
  var DIR_TEXT = { up: "호재", down: "악재", mixed: "엇갈림" };

  root.SPREAD = { relType: relType, build: build, partners: partners, rivals: rivals, around: around, spread: spread, REL_TEXT: REL_TEXT, DIR_TEXT: DIR_TEXT };
})(typeof window !== "undefined" ? window : globalThis);
