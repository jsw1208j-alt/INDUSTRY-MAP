"""map.html → map2.html (개인판 2 지도).

개인판 지도(map.html)는 그대로 두고, 뉴스가 들어가던 자리에 Claude 사실 요약을 넣은 사본을 만든다.
- 뉴스 탭 대신 '요약' 탭(v2.html)
- 산업 지도: '최근 뉴스' → '사실 요약' (data/digest.json + data/digest_month.json)
- 회사 시트: '최근 뉴스' → 그 회사가 나온 사실, '기업 카드' → v2.html#co-<id>
- 흐름도 칸 배지: '뉴스 n' → '사실 n'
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
s = sub_once(r'<nav class="apptabs" aria-label="화면 전환">.*?</nav>',
             '<nav class="apptabs" aria-label="화면 전환"><a href="v2.html">요약</a><a href="#overview" aria-current="page">지도</a></nav>', s)
s = sub_once(r"<title>(.*?)</title>", r"<title>\1 · 개인판 2</title>", s)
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
      '<p class="ntitle">' + esc(f.text) + "</p>" + (src ? '<p class="nmeta">출처 ' + src + "</p>" : "") + "</li>";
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
    Promise.all([get("data/digest.json"), get("data/digest_month.json"), get("data/brief.json")]).then(function (res) {
      var brief = (res[2] && res[2].chains) || {}; res = res.slice(0, 2);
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
      FD = { byChain: byChain, byCo: byCo, all: all, ok: true, brief: brief };
      var y = window.pageYOffset; draw(); window.scrollTo(0, y);
      if (newsFirst && cur && cur.kind === "company" && !sheet.hidden) companySheet(cur.id, null, true);
      newsFirst = false;
    });
  }''')
if "index.html" in s.replace('href="index.html"', "X"):
    pass
left = [m.start() for m in re.finditer(r"index\.html|company\.html", s)]
if left:
    sys.exit("남은 뉴스 링크: %d곳" % len(left))
(ROOT / "map2.html").write_text(s, encoding="utf-8")
print("map2.html 생성")
