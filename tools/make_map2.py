"""map.html → map2.html (개인판 2 지도).

개인판 지도(map.html)는 그대로 두고, 뉴스가 들어가던 자리에 Claude 사실 요약을 넣은 사본을 만든다.
- 뉴스 탭 대신 '요약' 탭(v2.html)
- 산업 지도: '최근 뉴스' → '사실 요약' (data/digest.json + data/digest_month.json)
- 회사 시트: '최근 뉴스' → 그 회사가 나온 사실, '기업 카드' → v2.html#co-<id>
- 흐름도 칸 배지: '뉴스 n' → '사실 n'
- 사실 하나가 번지는 모습: map2.html#f-<산업>-<사실 id> 로 열면 흐름도 칸에 호재(빨강)·악재(파랑)가
  직접 → 1단계 → 2단계 순서로 켜진다. 계산은 spread.js (v2.html 과 같은 것)
map.html 을 고친 뒤에는 `python tools/make_map2.py` 로 다시 만든다.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
src = (ROOT / "map.html").read_text(encoding="utf-8")


def sub_once(pat, rep, s, flags=0):
    out, n = re.subn(pat, rep, s, count=1, flags=flags)
    if n != 1:
        sys.exit("패턴을 못 찾음: " + pat[:60])
    return out


def replace_func(s, name, body):
    """'  function name(' 부터 다음 '\n  function ' 또는 '\n  var ' 직전까지를 body 로 바꾼다."""
    start = s.find("\n  function " + name + "(")
    if start < 0:
        sys.exit("함수 없음: " + name)
    m = re.compile(r"\n  (function |var |// )").search(s, start + 5)
    return s[:start] + "\n" + body.rstrip() + s[m.start():]


s = src
# 위쪽 막대: 한다리(v2.html)와 같은 모양. 뒤로 가기(한다리로) + 다리 표시 + '지도', 오른쪽에 작은 버튼 셋.
# 좁은 휴대폰(320~360px)에서도 한 줄에 들어가게 버튼 글자를 줄였다 (넘치면 앱 화면 전체가 옆으로 눌려 보인다)
s = sub_once(r'<nav class="apptabs" aria-label="화면 전환">.*?</nav>',
             '<a class="hback" href="v2.html" aria-label="한다리로 돌아가기"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 5l-7 7 7 7"/></svg></a>'
             '<a class="hmark" href="#overview"><i><svg viewBox="0 0 14 14" aria-hidden="true"><path d="M4 9.4C4 4.6 10 4.6 10 9.4" fill="none" stroke="#fff" stroke-width="1.9" stroke-linecap="round"/><circle cx="4" cy="9.4" r="1.8" fill="#fff"/><circle cx="10" cy="9.4" r="1.8" fill="#FFD43B"/></svg></i>지도</a>', s)
s = sub_once(r'(<path d="M2\.5 4h11M2\.5 8h11M2\.5 12h11"/></svg>)지도 목록', r'\1목록', s)
s = sub_once(r'(id="nav-index">)종목 색인', r'\1색인', s)
s = sub_once(r"<title>(.*?)</title>", r"<title>\1 · 개인판 2</title>", s)
# 아이폰·안드로이드 홈 화면 앱(한다리): v2.html과 같은 이름·아이콘·manifest
s = sub_once(r"(<title>.*?</title>)",
             r'\1<meta name="apple-mobile-web-app-capable" content="yes"><meta name="mobile-web-app-capable" content="yes">'
             r'<meta name="apple-mobile-web-app-title" content="한다리"><meta name="apple-mobile-web-app-status-bar-style" content="default">'
             r'<link rel="manifest" href="manifest.webmanifest"><link rel="icon" type="image/svg+xml" href="icons/handari.svg">'
             r'<link rel="apple-touch-icon" sizes="180x180" href="icons/apple-touch-icon.png">', s)
s = s.replace("href=\"company.html?id=' + encodeURIComponent(id) + '\">기업 카드</a>",
              "href=\"v2.html#co-' + encodeURIComponent(id) + '\">사실 모아 보기</a>")
s = s.replace("(nn ? '<span class=\"nw\">뉴스 ' + nn", "(nn ? '<span class=\"nw\">사실 ' + nn")
s = s.replace("(RAW_CH[id] ? '<button type=\"button\" data-jump=\"s-news\">최근 뉴스</button>' : \"\")",
              "(factsOf(id).length || FD.brief[id] ? '<button type=\"button\" data-jump=\"s-news\">사실 요약</button>' : \"\")")

FD = r'''
  // ── 개인판 2: 뉴스 대신 Claude 사실 요약 (data/digest.json 최근 + data/digest_month.json 9월 이후)
  var FD = { byChain: {}, byCo: {}, all: [], ok: false, brief: {} };
  function factsOf(id) { return FD.byChain[id] || []; }
  function fDate(f) { var m = /^\d{4}-(\d{2})-(\d{2})/.exec(f.date || f.window_to || ""); return m ? (+m[1]) + "." + (+m[2]) : ""; }
  function fKey(f) { return f.date || (f.window_to || "").slice(0, 10); }
  function factLi(f, withChain) {
    var st = f.status === "confirmed" ? '<span class="badge cross">확인 ' + (f.sources || []).length + "곳</span>" : '<span class="badge gen">단독 보도</span>';
    var src = (f.sources || []).slice(0, 3).map(function (x) { var u = nUrl(x.url); return u ? '<a href="' + esc(u) + '" target="_blank" rel="noopener">' + esc(x.name) + "</a>" : esc(x.name); }).join(" · ");
    return '<li class="edge"><p class="nmeta"><span class="tm">' + esc(fDate(f)) + "</span>" + st +
      (withChain && CH[f.chain] ? '<a class="pill" href="#' + f.chain + '">' + esc(CH[f.chain].title) + "</a>" : "") + "</p>" +
      '<p class="ntitle">' + esc(f.text) + "</p>" + (f.why ? '<p class="nmeta" style="white-space:normal">' + esc(f.why) + "</p>" : "") + (src ? '<p class="nmeta">출처 ' + src + "</p>" : "") +
      (!withChain && (f.impact || []).length && f.chain === state.route ? '<button type="button" class="nmore" data-fact="' + esc(f.id) + '">지도에서 번지는 곳 보기 ↓</button>' : "") + "</li>";
  }

  // ── 개인판 2: 사실 하나가 공급망으로 번지는 모습. 계산은 spread.js (v2.html 과 같은 것)
  var FXID = null, FX = null, FXG = null, pendingFact = null, fxPending = false;
  var FX_T = { up: "호재", down: "악재", mixed: "엇갈림" };
  function fxGraph() {
    if (!FXG) FXG = SPREAD.build(E.map(function (e) { return [e[0], e[1], e[2], [].concat(e[4] || []), e[5] || null]; }), PEERS, function (id) { return !!C[id] && isEnt(id); },
      { rules: FD.rules, pair: fxPair, direct: SPREAD.directFn(FD.all) });   // 기준: config/spread_rules.json (v2.html 과 같다)
    return FXG;
  }
  // 거래 크기 확인: DART 공급계약 짝 또는 공시 연환산·정기보고서 비중 (v2.html wPair·wBig 과 같다)
  function fxPair(sup, cust) {
    var k = sup + ">" + cust, p = FD.wt && FD.wt.pairs && FD.wt.pairs[k], q = (FD.cu && FD.cu.pairs && FD.cu.pairs[k]) || (FD.se && FD.se.pairs && FD.se.pairs[k]);
    q = q && (q.show || q.aff) ? q : null;
    if (!p && !q) return null;
    var dart = !!(p && p.n);
    return { dart: dart, ratio: Math.max(dart ? p.ratio || 0 : 0, q ? q.ratio || 0 : 0) };
  }
  function fxCompute(chain) {
    FX = null;
    if (!FXID || state.focus || typeof SPREAD === "undefined") return;
    var f = null;
    for (var i = 0; i < FD.all.length; i++) if (FD.all[i].id === FXID) { f = FD.all[i]; break; }
    if (!f) { if (FD.ok) FXID = null; return; }                 // 아직 못 받았으면 기다리고, 받았는데 없으면 끈다
    if (f.chain !== chain) { FXID = null; return; }
    FX = { fact: f, by: {} };
    SPREAD.spread(fxGraph(), f).forEach(function (r) { if (C[r.id]) FX.by[r.id] = r; });
  }
  function fxCls(id) {
    if (!FX) return "";
    var r = FX.by[id];
    return r ? " fx fx-" + (r.dir || "none") + " fx-l" + r.lv + (r.est ? " fx-est" : "") : " dim";
  }
  function fxTag(id) {
    var r = FX && FX.by[id];
    if (!r) return "";
    var t = r.lv === 0 ? (FX_T[r.dir] || "언급") : !r.dir ? "연결만" : (r.est ? "추정 " : "") + FX_T[r.dir] + (r.dir === "mixed" ? "" : " 가능");
    return '<span class="fxt">' + (r.lv === 0 ? "직접 · " : r.lv + "단계 · ") + t + "</span>";
  }
  function fxBar(id) {
    var f = FX.fact, n = [0, 0, 0], off = 0;
    Object.keys(FX.by).forEach(function (k) { if (stageNodes[id].has(k)) n[FX.by[k].lv]++; else off++; });
    return '<div class="factbar" id="s-fx" role="status"><p class="fb-t">' + (FX_T[f.tone] ? '<span class="fxt fxt-' + f.tone + '">' + FX_T[f.tone] + "</span> " : "") + esc(f.text) + "</p>" +
      (f.why ? '<p class="fb-w">' + esc(f.why) + "</p>" : "") +
      '<p class="fb-l"><span class="k up">빨강 = 호재</span><span class="k down">파랑 = 악재</span><span>이 지도에서 직접 ' + n[0] + "곳 → 1단계 " + n[1] + "곳 → 2단계 " + n[2] + "곳" + (off ? " · 지도 밖 " + off + "곳" : "") + "</span></p>" +
      '<div class="fb-a"><a href="v2.html#f-' + esc(f.id) + '">단계별로 자세히 →</a><button type="button" data-unfact>해제</button></div></div>';
  }
  function fxJump() {
    if (!FXID || !fxPending || !document.getElementById("s-fx")) return false;
    fxPending = false; scrollToId("s-fx"); return true;
  }
'''
s = s.replace("\n  // ── 뉴스 연동", FD + "\n  // ── 뉴스 연동", 1)
s = replace_func(s, "newsCount24", "  function newsCount24(id) { return (FD.byCo[id] || []).length; }")
s = replace_func(s, "newsSection", r'''  function newsSection(id) {
    var l = factsOf(id);
    var bf = FD.brief[id];
    if (!l.length && !bf) return "";
    var bh = bf ? '<div class="edges" style="margin-bottom:10px"><div class="edge"><p class="ntitle"><b>' + esc(bf.line) + "</b></p>" + (bf.points || []).map(function (x) { return '<p class="nmeta" style="white-space:normal;line-height:1.5">· ' + esc(x) + "</p>"; }).join("") + "</div></div>" : "";
    return '<section class="sec" id="s-news"><h2>사실 요약</h2><p class="sec-sub">Claude가 기사·실적 발표에서 확인한 사실, 최신순. 흐름도 칸의 <span class="badge cross">사실 n</span>은 그 회사가 나온 사실 수입니다.</p>' + bh +
      '<div class="news"><ul class="edges">' + l.slice(0, 6).map(function (f) { return factLi(f, false); }).join("") +
      '</ul><a class="nmore" href="v2.html#' + id + '">' + esc(CH[id].title) + " 요약 " + l.length + "건 모두 보기 →</a></div></section>";
  }''')
s = replace_func(s, "newsBlock", r'''  function newsBlock(id) {
    var l = FD.byCo[id] || [];
    if (!l.length) return "";
    return '<section class="pblock"><h3>사실 요약<span class="n">' + l.length + '</span></h3><div class="rels"><ul class="edges">' +
      l.slice(0, 5).map(function (f) { return factLi(f, true); }).join("") +
      '</ul></div><a class="nmore" href="v2.html#co-' + id + '">이 회사 사실 모두 보기 →</a></section>';
  }''')
s = replace_func(s, "newsTop", r'''  function newsTop() {
    if (!FD.ok || !FD.all.length) return "";
    var top = FD.all.filter(function (f) { return f.status === "confirmed"; }).slice(0, 4);
    return '<section class="sec"><h2>최근 확인된 사실</h2><p class="sec-sub">여러 곳에서 확인된 최신 사실. 산업 이름을 누르면 그 지도로 갑니다.</p><div class="news"><ul class="edges">' +
      top.map(function (f) { return factLi(f, true); }).join("") + '</ul><a class="nmore" href="v2.html">요약 전체 보기 →</a></div></section>';
  }''')
s = replace_func(s, "loadNews", r'''  function loadNews() {
    function get(u) { return fetch(u + "?t=" + Date.now(), { cache: "no-store" }).then(function (r) { return r.ok ? r.json() : null; }).catch(function () { return null; }); }
    Promise.all([get("data/digest.json"), get("data/digest_month.json"), get("data/brief.json"), get("config/spread_rules.json"), get("data/weights.json"), get("data/customers.json"), get("data/customers_sec.json")]).then(function (res) {
      var brief = (res[2] && res[2].chains) || {}, rules = res[3], wt = res[4], cu = res[5], se = res[6]; res = res.slice(0, 2);
      var byChain = {}, byCo = {}, all = [], seen = {};
      res.forEach(function (d) {
        if (!d || !d.chains) return;
        Object.keys(d.chains).forEach(function (ch) {
          (d.chains[ch] || []).forEach(function (f) {
            if (seen[f.id]) return; seen[f.id] = 1;
            var g = Object.assign({ chain: ch }, f);
            (byChain[ch] = byChain[ch] || []).push(g); all.push(g);
            (f.companies || []).forEach(function (c) { (byCo[c] = byCo[c] || []).push(g); });
          });
        });
      });
      function srt(l) { l.sort(function (a, z) { return fKey(z).localeCompare(fKey(a)); }); }
      Object.keys(byChain).forEach(function (k) { srt(byChain[k]); });
      Object.keys(byCo).forEach(function (k) { srt(byCo[k]); });
      srt(all);
      FD = { byChain: byChain, byCo: byCo, all: all, ok: true, brief: brief, rules: rules, wt: wt, cu: cu, se: se }; FXG = null;
      var y = window.pageYOffset; draw(); if (!fxJump()) window.scrollTo(0, y);
      if (newsFirst && cur && cur.kind === "company" && !sheet.hidden) companySheet(cur.id, null, true);
      newsFirst = false;
    });
  }''')
# ── 사실 하나가 번지는 모습 (흐름도 칸에 호재·악재 켜기)
def exact_once(a, b, s):
    if s.count(a) != 1:
        sys.exit("문자열이 %d번 나옴: %s" % (s.count(a), a[:60]))
    return s.replace(a, b)


FX_CSS = """/* 개인판 2: 사실 하나가 번지는 모습 */
.tile.fx { animation: fxin .5s ease both; }
.tile.fx-l1 { animation-delay: .35s; }
.tile.fx-l2 { animation-delay: .8s; border-style: dashed; }
.tile.fx-est { border-style: dashed; opacity: .8; }
.tile.fx-up { border-color: #d2382b; background: rgba(210, 56, 43, .14); }
.tile.fx-down { border-color: #1f5fc6; background: rgba(31, 95, 198, .14); }
.tile.fx-mixed, .tile.fx-none { border-color: var(--ink); background: var(--surface-2); }
.tile.fx-l0 { box-shadow: inset 0 0 0 1.5px var(--ink); }
.tile.fx-l0.fx-up { box-shadow: inset 0 0 0 1.5px #d2382b; }
.tile.fx-l0.fx-down { box-shadow: inset 0 0 0 1.5px #1f5fc6; }
.fxt { justify-self: start; display: inline-block; margin-top: 5px; font-size: 11px; font-weight: 700; border-radius: 6px; padding: 0 6px; line-height: 1.7; color: var(--ink); background: var(--surface-2); }
.fx-up .fxt, .fxt.fxt-up { color: #d2382b; background: rgba(210, 56, 43, .16); }
.fx-down .fxt, .fxt.fxt-down { color: #1f5fc6; background: rgba(31, 95, 198, .16); }
@keyframes fxin { from { opacity: .1; transform: scale(.92); } to { opacity: 1; transform: none; } }
@media (prefers-reduced-motion: reduce) { .tile.fx { animation: none; } }
.factbar { display: grid; gap: 7px; padding: 12px 14px; border-radius: 12px; border: 1px solid var(--ink); background: var(--surface); }
.factbar p { margin: 0; }
.factbar .fb-t { font-size: 15px; font-weight: 600; line-height: 1.5; overflow-wrap: anywhere; }
.factbar .fb-t .fxt { margin: 0 2px 0 0; vertical-align: 1px; }
.factbar .fb-w { font-size: 13.5px; color: var(--muted); line-height: 1.5; }
.factbar .fb-l { display: flex; flex-wrap: wrap; gap: 4px 10px; font-size: 12.5px; color: var(--muted); }
.factbar .fb-l .k { font-weight: 700; }
.factbar .fb-l .k.up { color: #d2382b; }
.factbar .fb-l .k.down { color: #1f5fc6; }
.factbar .fb-a { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 12px; font-size: 13.5px; }
.factbar .fb-a a { font-weight: 600; color: var(--accent); text-decoration: none; }
.factbar .fb-a button { margin-left: auto; border: 1px solid var(--line); background: var(--surface); color: var(--ink); border-radius: 999px; padding: 3px 12px; font-size: 13px; cursor: pointer; }
"""
s = exact_once('<script src="newsfilter.js"></script>', '<script src="newsfilter.js"></script>\n<script src="spread.js"></script>', s)
HANDARI_CSS = """
/* 한다리(v2.html)와 같은 생김새: 같은 색·같은 글꼴, 한글에 고정폭 글꼴을 쓰지 않는다(글자가 옆으로 벌어져 보임) */
:root { --bg: #F3F5F4; --surface-2: #ECEFED; --ink: #16201C; --muted: #67736D; --line: #E6EAE7; --font-mono: var(--font-body); }
body { font-variant-numeric: tabular-nums; }
.eyebrow { font-family: var(--font-body); letter-spacing: 0; text-transform: none; font-size: 13px; font-weight: 600; }
.row-h, .group h3, .sheet-body h3 { letter-spacing: 0; font-weight: 600; }
.bar { border-bottom: 0; box-shadow: 0 1px 0 var(--line); }
.bar .wrap { min-height: 56px; gap: 6px; flex-wrap: nowrap; }
.hback { flex: none; display: inline-grid; place-items: center; width: 40px; height: 40px; margin-left: -10px; border-radius: 12px; color: var(--ink); text-decoration: none; }
.hback:hover { background: var(--surface-2); }
.hback svg { width: 24px; height: 24px; }
.hmark { flex: 1; min-width: 0; display: inline-flex; align-items: center; gap: 8px; font-weight: 700; font-size: 16px; letter-spacing: -0.02em; color: var(--ink); text-decoration: none; white-space: nowrap; }
.hmark i { flex: none; width: 22px; height: 22px; border-radius: 7px; background: #0A6A56; display: grid; place-items: center; }
.hmark i svg { width: 14px; height: 14px; }
.navbtn { border: 0; box-shadow: inset 0 0 0 1px #D2D9D5; height: 34px; padding: 0 11px; font-weight: 600; }
.navbtn:hover { box-shadow: inset 0 0 0 1px var(--accent); }
@media (max-width: 430px) { .navbtn { padding: 0 10px; font-size: 13px; } }
@media (max-width: 340px) { .hmark { font-size: 15px; } .navbtn { padding: 0 8px; } }
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) { --bg: #0D1311; --line: #2B3631; } .navbtn { box-shadow: inset 0 0 0 1px #2B3631; } }
"""
i = s.index("</style>")
s = s[:i] + FX_CSS + s[i:]
i = s.index('</style>\n\n<nav class="bar"')                # 큰 스타일 맨 끝에 붙여야 앞의 규칙을 덮는다
s = s[:i] + HANDARI_CSS + s[i:]
s = exact_once('    if (fset) cls += id === state.focus ? " on" : (fset.has(id) ? "" : " dim");',
               '    if (fset) cls += id === state.focus ? " on" : (fset.has(id) ? "" : " dim");\n    else cls += fxCls(id);', s)
s = exact_once("(nn ? '<span class=\"nw\">사실 ' + nn + \"</span>\" : \"\") + \"</button>\";",
               "(nn ? '<span class=\"nw\">사실 ' + nn + \"</span>\" : \"\") + (fset ? \"\" : fxTag(id)) + \"</button>\";", s)
s = exact_once('    var fset = state.focus ? neighbors(state.focus) : null;\n    var h = "";\n    h += \'<div class="crumbs">',
               '    var fset = state.focus ? neighbors(state.focus) : null;\n    fxCompute(id);\n    var h = "";\n    h += \'<div class="crumbs">', s)
s = exact_once("    h += '<section class=\"sec\" id=\"s-flow\"><h2>흐름도</h2>",
               "    if (FX) h += fxBar(id);\n    h += '<section class=\"sec\" id=\"s-flow\"><h2>흐름도</h2>", s)
s = exact_once('  function draw() {\n    if (CH[state.route]) renderChain(state.route);',
               '  function draw() {\n    if (!CH[state.route]) FX = null;\n    if (CH[state.route]) renderChain(state.route);', s)
s = exact_once('    var coHit = h.match(/^co-(.+)$/), openCo = null;',
               '    var coHit = h.match(/^co-(.+)$/), openCo = null;\n'
               '    var fxHit = h.match(/^f-(.+)-([0-9a-f]{12})$/);\n'
               '    if (fxHit && CH[fxHit[1]]) { pendingFact = fxHit[2]; h = fxHit[1]; try { history.replaceState(null, "", "#" + h); } catch (e) {} }', s)
s = exact_once('    if (changed) { state.focus = null; state.filter = "all"; }',
               '    if (changed) { state.focus = null; state.filter = "all"; FXID = null; }\n'
               '    if (pendingFact && CH[r]) { FXID = pendingFact; fxPending = true; state.focus = null; }\n'
               '    pendingFact = null;', s)
s = exact_once('    if ((changed || state.focus) && !pendingJumpUsed) {\n      if (state.focus) scrollToId("s-flow"); else window.scrollTo(0, 0);\n    }',
               '    if (fxJump()) { /* 번지는 모습으로 이동했다 */ }\n'
               '    else if ((changed || state.focus) && !pendingJumpUsed) {\n      if (state.focus) scrollToId("s-flow"); else window.scrollTo(0, 0);\n    }', s)
s = exact_once('    if (t.hasAttribute("data-unfocus")) {',
               '    if (t.hasAttribute("data-unfact")) { FXID = null; var yf = window.pageYOffset; draw(); window.scrollTo(0, yf); return; }\n'
               '    if (t.hasAttribute("data-fact")) { FXID = t.getAttribute("data-fact"); fxPending = true; state.focus = null; draw(); fxJump(); return; }\n'
               '    if (t.hasAttribute("data-unfocus")) {', s)

# 한다리 2.0: 한다리 '지도' 탭 안(iframe)에서 열리면 뒤로 가기를 숨기고, 한다리 화면으로 가는 링크는 바깥 창에서 연다
EMBED_JS = """<script>
(function () {
  var inFrame = false; try { inFrame = window.self !== window.top; } catch (e) { inFrame = true; }
  if (!inFrame) return;
  document.documentElement.classList.add("embed");
  var hm = document.querySelector(".hmark"); if (hm && hm.lastChild && hm.lastChild.nodeType === 3) hm.lastChild.textContent = "처음";   // 바깥 화면에 이미 '지도'가 있으니 겹치지 않게
  document.addEventListener("click", function (e) {
    var a = e.target.closest ? e.target.closest("a[href]") : null; if (!a) return;
    var h = a.getAttribute("href") || "";
    if (h.indexOf("v2.html") !== 0) return;
    e.preventDefault();
    var hs = h.slice(7);
    try {
      var top = window.top;
      if (/\\/v2(\\.html)?$/.test(top.location.pathname) && hs.charAt(0) === "#") top.location.hash = hs.slice(1);
      else top.location.href = h;
    } catch (x) { window.open(h, "_top"); }
  }, true);
})();
</script>
<style>.embed .hback, .embed .hmark i { display: none; } .embed body::before { display: none; } .embed .bar { top: 0; }</style>
</body>"""
s = exact_once("</body>", EMBED_JS, s)

left = [m.start() for m in re.finditer(r"index\.html|company\.html", s)]
if left:
    sys.exit("남은 뉴스 링크: %d곳" % len(left))
(ROOT / "map2.html").write_text(s, encoding="utf-8")
print("map2.html 생성")
