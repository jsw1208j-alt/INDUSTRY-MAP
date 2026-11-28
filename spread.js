// 공급망으로 번지는 영향 계산. 개인판 2의 요약(v2.html)과 지도(map2.html)가 같이 쓴다.
// 파이썬 쪽(tools/spreadrules.py: 레이더·조용한 종목·공시보다 먼저)도 같은 규칙으로 돈다. test_spread.py 가 둘의 결과를 맞춰 본다.
//
// 사실(fact)에는 Claude 가 붙인 호재·악재 표시가 있다 (digest.py 가 형식을 검사한다):
//   impact: [{ co: 종목 id, dir: "up"|"down"|"mixed", sup: 공급사에 주는 영향, cust: 고객사에 주는 영향, peer: 경쟁사에 주는 영향 }]
// 여기서는 그 표시를 공급망 지도의 거래 관계·경쟁 묶음에 얹어, 기사에 이름이 없는 회사까지 번지는 곳을 계산한다.
//   0단계: 기사에 이름이 나온 회사 (표시가 없으면 방향 없이 '언급')
//   1단계: 그 회사의 공급사·고객사·경쟁사
//   2단계: 1단계 공급사의 공급사, 1단계 고객사의 고객사 (같은 산업 지도 안의 거래만)
//
// 기준(config/spread_rules.json, build 의 opts.rules 로 받는다. 없으면 예전 계산 그대로):
//   1) 사실 자격: 여러 언론이 확인했거나 DART 로 확인된 사실만 옆으로 번진다. 단독 보도·기대·전망·제목만 본 사실·
//      이미 공개된 일을 늦게 다룬 사실은 이름이 나온 회사만 표시하고, 옆 회사는 방향 없이 '연결'로만 보인다 (hold).
//   2) 품목: 사실이 가리킨 품목(VLCC, LNG선, HBM, 변압기 …)과 거래 품목이 같은 갈래에서 어긋나면 번지지 않는다.
//   3) 비중: 1단계 공급사·고객사는 세 단계로 나눈다.
//      확인(est 없음) = DART 공급계약·정기보고서·SEC 주요 고객·사람이 출처를 붙인 핵심 거래로 크기가 확인된 짝.
//      추정(est: true) = 크기는 모르지만 사실 자격과 품목이 맞는 짝. 방향은 붙이되 화면에 '추정'으로 보이고,
//                        알림·조용한 종목·공시보다 먼저 같은 성적 계산에는 쓰지 않는다. 경쟁사 번짐도 추정이다.
//      2단계는 확인된 1단계에서 확인된 거래로만.
//   4) 경쟁사: 사고·파업·제재처럼 한쪽이 잃으면 다른 쪽이 얻는 일, 또는 입찰·점유율처럼 경쟁이 문장에 드러난 일만 반대 방향.
//      업계 전체에 부는 일(정책·업황·관세…)은 같은 방향만. 인수·실적·투자·전망 등은 경쟁사로 번지지 않는다.
//   4-1) 참가자가 정해진 일(입찰·선정)은 fact.peer_only 에 적힌 회사에게만 경쟁사 번짐을 준다.
//   5) 직접 증거 우선: 번진 회사에 그 무렵 자기 사실이 있고 방향이 반대면, 번진 방향을 지우고 '연결'로 둔다 (conflict).
(function (root) {
  "use strict";

  // 관계 설명(품목)으로 거래·지분·기술·자금을 가른다. 번지는 계산에는 거래만 쓴다.
  var RX_MONEY = /대금|요금|수수료|회사채|채권|자금|구독|광고비|약가|이자|(^|[^장])비용|결정|배당/;   // '장비용'은 돈이 아니다
  var RX_STAKE = /최대주주|주주|지분|자회사|계열|투자|인수/;
  var RX_TECH = /라이선스|기술|옵션|IP|협력|공동|합작|협약|컨소시엄|의향서/;
  // 관계 종류는 tools/edge_types.py 가 정해 data/graph.json 거래 정보(e[4].t)에 넣는다. 그게 없을 때만 낱말로 짐작한다.
  var TYPES = { trade: 1, stake: 1, tech: 1, money: 1, policy: 1 };
  function relType(w, m) {
    if (m && TYPES[m.t]) return m.t;
    w = w || "";
    if (RX_MONEY.test(w)) return "money";
    if (RX_STAKE.test(w)) return "stake";
    if (RX_TECH.test(w)) return "tech";
    return "trade";
  }

  var NOT_RIVALS = /돈을 댄|투자한/;
  var TODAY = new Date().toISOString().slice(0, 7);   // until(YYYY-MM)과 견준다

  // ── 규칙 읽기
  function compile(rules) {
    if (!rules) return null;
    var R = { raw: rules, scopes: [], peer: rules.peer || {}, gate: rules.fact_gate || {}, weight: rules.weight || {} };
    ((rules.item || {}).scopes || []).forEach(function (s) {
      R.scopes.push({ id: s.id, fam: s.fam, fact: new RegExp(s.fact), edge: new RegExp(s.edge || s.fact) });
    });
    R.cond = {};
    Object.keys(R.peer.cond_kinds || {}).forEach(function (k) { R.cond[k] = new RegExp(R.peer.cond_kinds[k]); });
    R.sector = R.peer.sector_words ? new RegExp(R.peer.sector_words) : null;
    return R;
  }
  // 문장이 가리키는 품목: { 갈래: { 품목 id: 1 } }
  function scopesOf(R, text, which) {
    var out = {};
    if (!R) return out;
    text = String(text || "");
    R.scopes.forEach(function (s) {
      if ((which === "edge" ? s.edge : s.fact).test(text)) (out[s.fam] = out[s.fam] || {})[s.id] = 1;
    });
    return out;
  }
  // 거래 품목이 사실과 맞나: "ok" 맞음(또는 거래 쪽 품목이 없음) · "off" 같은 갈래에서 어긋남 · "unk" 거래는 품목이 있는데 사실이 그 갈래 품목을 말하지 않음.
  // 2026-11-28 실사: 예전에는 "unk" 를 표시 없이 통과시켰다. 규칙 item.unknown: "flag" = 번지되 '품목 미확인'(why.iu) 표시,
  //   "est" = 추정으로 (성적 계산·2단계에서 빠짐). 지금은 "flag" — 까닭은 tools/spreadrules.py item_state
  function unkEst(R, ist) { return ist === "unk" && !!R && (R.raw.item || {}).unknown === "est"; }
  function itemState(R, factScopes, label) {
    if (!R) return "ok";
    var es = scopesOf(R, label, "edge"), unk = false, fams = Object.keys(es);
    for (var i = 0; i < fams.length; i++) {
      var fs = factScopes[fams[i]];
      if (fs && !Object.keys(es[fams[i]]).some(function (id) { return fs[id]; })) return "off";
      if (!fs) unk = true;
    }
    // 사실이 어떤 품목도 말하지 않으면(실적·투자 계획처럼 회사 전체 소식) "ok". 다른 갈래 품목만 말할 때가 "unk"
    var pol = (R.raw.item || {}).unknown;
    return unk && Object.keys(factScopes).length && (pol === "est" || pol === "flag") ? "unk" : "ok";
  }
  function itemOK(R, factScopes, label) { return itemState(R, factScopes, label) !== "off"; }
  function factText(f) { return String((f.text || "") + " " + (f.why || "")); }
  // 번질 자격이 없는 까닭: "denied" | "weak" | "late" | "expected" | "title" | "single" | ""
  function factHold(R, f) {
    if (!R || f.assume) return "";
    var g = R.gate;
    if ((g.hold_states || []).indexOf(f.state || "") >= 0) return f.state;
    var flags = g.hold_flags || [];
    for (var i = 0; i < flags.length; i++) if (f[flags[i]]) return flags[i];
    if ((g.hold_basis || []).indexOf(f.basis || "") >= 0) return f.basis;
    var need = g.need_status || [];
    if (!need.length || need.indexOf(f.status || "") >= 0) return "";
    var or = g.or_flags || [];
    for (var j = 0; j < or.length; j++) if (f[or[j]]) return "";
    return "single";
  }
  // 거래 크기가 확인된 짝인가 (공급하는 쪽 sup → 받는 쪽 cust)
  function strong(G, sup, cust) {
    var R = G.R;
    if (!R) return true;
    if (G.core[sup + ">" + cust]) return true;
    var p = G.pair ? G.pair(sup, cust) : null;
    if (!p) return false;
    if (R.weight.dart_any !== false && p.dart) return true;
    return (p.ratio || 0) >= (R.weight.strong_ratio || 0);
  }
  // 업계 전체에 부는 일인가: 정책·시장 갈래, 업계 낱말, 또는 같은 경쟁 묶음의 두 회사가 같은 방향으로 이름이 나옴
  function sectorWide(G, f) {
    var R = G.R;
    if ((R.peer.same_dir_kinds || []).indexOf(f.kind || "") >= 0) return true;
    if (R.sector && R.sector.test(String(f.text || ""))) return true;     // 이유(why)가 아니라 사실 문장으로만 판단
    var by = {};
    (f.impact || []).forEach(function (e) {
      (G.peersOf[e.co] || []).forEach(function (p, i) {
        var k = p.ch + "|" + p.t + "|" + e.dir;
        by[k] = (by[k] || 0) + 1;
      });
    });
    return Object.keys(by).some(function (k) { return by[k] >= 2 && !/\|mixed$/.test(k); });
  }
  // 경쟁사로 번질 수 있는가
  function peerOK(G, f, e) {
    var R = G.R;
    if (!R || f.assume) return true;                          // '만약에'·일정 시나리오: 가정을 그대로 보여 준다
    if (sectorWide(G, f)) return e.peer === e.dir;              // 업계 전체 일은 같은 방향만
    var k = f.kind || "";
    if ((R.peer.allow_kinds || []).indexOf(k) >= 0) return true;
    var rx = R.cond[k];
    return !!rx && rx.test(String(f.text || ""));
  }

  // edges: [[공급하는 쪽, 받는 쪽, 품목, [산업 id...]]], peers: [{ch, t, m: [id...]}], isEnt(id): 기업이 아닌 정부·시장·고객군인가
  // opts: { rules: config/spread_rules.json, pair(sup, cust) → {dart: bool, ratio: %} | null, direct(id, fact) → 그 무렵 그 회사 자기 사실의 방향 }
  function build(edges, peers, isEnt, opts) {
    opts = opts || {};
    var G = { ins: {}, outs: {}, peersOf: {}, isEnt: isEnt || function () { return false; },
      R: compile(opts.rules), pair: opts.pair || null, direct: opts.direct || null, core: {} };
    (edges || []).forEach(function (e) {
      if (e[4] && e[4].ended) return;                 // 끝난 거래 (지도에 '종료'로 적힌 것)
      if (e[4] && e[4].rej) return;                   // 관계선 검수에서 기각된 거래 (config/edge_review.json → tools/edge_evidence.py)
      if (e[4] && e[4].until && e[4].until < TODAY) return;   // 끝난 날이 적힌 거래 (config/edge_meta.json until)
      if (e[4] && e[4].core) G.core[e[0] + ">" + e[1]] = e[4].core;   // 사람이 출처를 붙여 지정한 핵심 거래 (config/core_edges.json)
      (G.outs[e[0]] = G.outs[e[0]] || []).push(e);
      (G.ins[e[1]] = G.ins[e[1]] || []).push(e);
    });
    // 묶음 고객군(하이퍼스케일러 등, config/entity_members.json): 묶음 칸의 거래를 그 안 회사의 거래로도 본다.
    // 그 회사 쪽(ins/outs[회사])에만 넣는다. 공급사 쪽 사실이 고객 다섯 곳에 한꺼번에 퍼지지 않게.
    var GRP = opts.groups || {};
    Object.keys(GRP).forEach(function (g) {
      (GRP[g] || []).forEach(function (m) {
        (G.ins[g] || []).forEach(function (e) {
          if (e[0] === m) return;
          (G.ins[m] = G.ins[m] || []).push([e[0], m, e[2], e[3], Object.assign({}, e[4] || {}, { grp: g })]);
        });
        (G.outs[g] || []).forEach(function (e) {
          if (e[1] === m) return;
          (G.outs[m] = G.outs[m] || []).push([m, e[1], e[2], e[3], Object.assign({}, e[4] || {}, { grp: g })]);
        });
      });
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
    var typed = (list || []).filter(function (e) { return relType(e[2], e[4]) === "trade"; });
    var use = chain ? typed.filter(function (e) { return inChain(e, chain); }) : typed;
    if (!use.length && !strict) use = typed;
    var seen = {}, out = [];
    use.forEach(function (e) {
      var o = e[idx];
      if (seen[o]) return;
      seen[o] = 1;
      var x = { id: o, label: e[2] };
      if (e[4] && e[4].grp) x.grp = e[4].grp;         // 묶음 고객군을 거쳐 잡힌 상대
      out.push(x);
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

  // 사실 하나가 번지는 곳. [{ id, dir: "up"|"down"|"mixed"|"", lv: 0|1|2, why: [{ via, rel, label, dir, est }], est?, hold?, conflict? }]
  //   rel: "sup"(via 의 공급사) "cust"(via 의 고객사) "peer"(via 의 경쟁사) "sup2" "cust2"(한 다리 더)
  //   est: 방향은 있지만 추정(거래 크기 미확인·경쟁사). 없으면 확인.
  //   dir 이 "" 인 1단계 줄 = 방향 없이 '연결'만: hold(사실 자격 없음: 까닭) · conflict(그 회사 자기 사실과 반대)
  function spread(G, fact) {
    var R = G.R, res = {}, order = [], chain = fact.chain || null;
    var hold = factHold(R, fact), fs = scopesOf(R, factText(fact), "fact");
    function put(id, dir, lv, via, rel, label, est, iu) {
      var r = res[id];
      if (r && r.lv === 0) return;                    // 기사에 이름이 나온 회사는 직접 표시를 따른다
      est = !!(dir && est);
      if (!r) { r = res[id] = { id: id, dir: dir, lv: lv, why: [] }; if (est) r.est = true; order.push(r); }
      else {
        if (lv < r.lv) r.lv = lv;
        if (!dir) { /* 방향 없는 연결은 기존 방향을 바꾸지 않는다 */ }
        else if (!r.dir) { r.dir = dir; if (est) r.est = true; else delete r.est; }
        else if (r.dir === dir) { if (!est) delete r.est; }
        else if (r.est && !est) { r.dir = dir; delete r.est; }   // 확인된 방향이 추정을 이긴다
        else if (!r.est && est) { /* 확인된 방향을 지킨다 */ }
        else r.dir = "mixed";
      }
      var w = { via: via, rel: rel, label: label || "", dir: dir };
      if (est) w.est = true;
      if (iu) w.iu = true;                            // 품목 미확인 (사실이 이 거래의 품목을 말하지 않음)
      r.why.push(w);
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
        if (e.sup) p.sup.forEach(function (x) {
          var ist = itemState(R, fs, x.label);
          if (ist === "off") return;
          put(x.id, hold ? "" : e.sup, 1, e.co, "sup", x.label, x.grp || unkEst(R, ist) || !strong(G, x.id, e.co), ist === "unk");
        });
        if (e.cust) p.cust.forEach(function (x) {
          var ist = itemState(R, fs, x.label);
          if (ist === "off") return;
          put(x.id, hold ? "" : e.cust, 1, e.co, "cust", x.label, x.grp || unkEst(R, ist) || !strong(G, e.co, x.id), ist === "unk");
        });
      }
      if (e.peer && !hold && peerOK(G, fact, e)) rivals(G, e.co, chain).forEach(function (x) {
        if (fact.peer_only && fact.peer_only.indexOf(x.id) < 0) return;   // 입찰처럼 참가자가 정해진 일은 참가자에게만
        var ist = itemState(R, fs, x.label);
        if (ist === "off") return;
        put(x.id, e.peer, 1, e.co, "peer", x.label, !!R, ist === "unk");          // 경쟁사 번짐은 크기를 모르니 추정
      });
    });
    if (hold) order.forEach(function (r) { if (r.lv === 1) r.hold = hold; });
    // 직접 증거 우선: 번진 회사의 그 무렵 자기 사실이 반대 방향이면 번진 방향을 지운다
    if (G.direct) order.forEach(function (r) {
      if (r.lv !== 1 || !r.dir || r.dir === "mixed") return;
      var d = G.direct(r.id, fact);
      if ((d === "up" || d === "down") && d !== r.dir) { r.conflict = d; r.dir = ""; }
    });
    order.filter(function (r) { return r.lv === 1 && r.dir && !r.est; }).forEach(function (r) {
      if (G.isEnt(r.id)) return;                      // 고객군·정부를 거쳐서는 더 번지지 않는다
      var seen = {};
      r.why.slice().forEach(function (w) {
        if (w.rel !== "sup" && w.rel !== "cust") return;
        if (!w.dir || w.est || seen[w.rel + w.dir]) return;
        seen[w.rel + w.dir] = 1;
        var p = partners(G, r.id, chain, true);
        (w.rel === "sup" ? p.sup : p.cust).forEach(function (x) {
          var ist = itemState(R, fs, x.label);
          if (ist === "off" || unkEst(R, ist)) return;            // 2단계: 품목 어긋남은 빼고, "est" 규칙이면 미확인도 뺀다
          if (R && !(w.rel === "sup" ? strong(G, x.id, r.id) : strong(G, r.id, x.id))) return;   // 2단계는 확인된 거래만
          put(x.id, w.dir, 2, r.id, w.rel + "2", x.label);
        });
      });
    });
    return order.sort(function (a, b) { return a.lv - b.lv; });
  }

  // 사실이 나온 날 (한국 날짜): date, 없으면 요약 구간 끝 + 9시간
  function factDay(f) {
    if (f.date) return f.date;
    if (!f.window_to) return "";
    return new Date(Date.parse(f.window_to) + 9 * 3600e3).toISOString().slice(0, 10);
  }
  // 회사 id → 그 무렵(±days일) 그 회사가 이름이 나온 사실의 직접 방향. 한 방향으로만 나왔을 때만 돌려준다.
  function directFn(facts, days) {
    days = days == null ? 1 : days;
    var by = {};
    (facts || []).forEach(function (f) {
      var d = factDay(f);
      if (!d) return;
      (f.impact || []).forEach(function (e) {
        if (e.dir === "up" || e.dir === "down") (by[e.co] = by[e.co] || []).push([d, e.dir, f.id]);
      });
    });
    return function (co, fact) {
      var d0 = factDay(fact);
      if (!d0) return "";
      var t0 = Date.parse(d0 + "T00:00:00Z"), seen = {};
      (by[co] || []).forEach(function (x) {
        if (x[2] === fact.id) return;
        if (Math.abs(Date.parse(x[0] + "T00:00:00Z") - t0) / 864e5 <= days) seen[x[1]] = 1;
      });
      var k = Object.keys(seen);
      return k.length === 1 ? k[0] : "";
    };
  }

  var REL_TEXT = { sup: "공급사", cust: "고객사", peer: "경쟁사", sup2: "공급사", cust2: "고객사", sup3: "공급사", cust3: "고객사" };
  var DIR_TEXT = { up: "호재", down: "악재", mixed: "엇갈림" };
  var HOLD_TEXT = { denied: "당사자 부인·해명", weak: "근거 약함", single: "한 곳만 보도", expected: "기대·전망 단계", title: "제목만 확인", late: "이미 공개된 일" };
  // 성적 계산(알림·조용한 종목·공시보다 먼저)에 쓰는 '확인된 방향'인가
  function sure(r) { return !!r.dir && !r.est; }

  root.SPREAD = { relType: relType, build: build, partners: partners, rivals: rivals, around: around, spread: spread,
    directFn: directFn, factDay: factDay, sure: sure,
    scopesOf: function (G, t) { return scopesOf(G && G.R, t, "fact"); }, factHold: function (G, f) { return factHold(G && G.R, f); },
    // ripple.js(1·2·3차 경로)가 같은 품목 규칙을 쓰도록: 사실 문장과 거래 품목 설명이 같은 갈래에서 어긋나지 않는가
    itemOK: function (G, fact, label) { var R = G && G.R; return itemOK(R, scopesOf(R, factText(fact), "fact"), label); },
    REL_TEXT: REL_TEXT, DIR_TEXT: DIR_TEXT, HOLD_TEXT: HOLD_TEXT };
})(typeof window !== "undefined" ? window : globalThis);
