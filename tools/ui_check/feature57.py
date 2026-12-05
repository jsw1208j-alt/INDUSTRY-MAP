"""HEF-T01 R2 기능 경로 57개 + 35개 산업 Chromium 점검 (실제 브라우저, 외부 요청 차단)

감사 표 feature_trace.csv(HEF-T01 v1.1)의 57개 기능 ID 를 그대로 쓴다. 경로마다:
  · 그 기능의 제목(#ttl)이 라우터가 정한 제목과 같은가 (모르는 경로는 조용히 홈으로 떨어지므로 '그려졌다'만으로는 부족)
  · 본문(#view)이 그려졌는가 (불러오는 중·불러오지 못함 문구가 아님, 글자 40자 이상)
  · 그 사이 자바스크립트 오류(pageerror) 0, 로컬 파일 404 0
상세 화면(질문·기업·사실·사건·이슈·테마)은 목록 화면에 실제로 걸린 첫 링크로 들어간다 (사용자 이동과 같게).

  python tools/ui_check/feature57.py <서빙할 폴더> <라벨> [넓이x높이]   → JSON 한 줄 + <폴더>/../feature57_<라벨>.csv
"""
import csv
import functools
import http.server
import json
import os
import sys
import threading

from playwright.sync_api import sync_playwright

root, label = sys.argv[1], sys.argv[2]
vw, vh = (int(x) for x in (sys.argv[3] if len(sys.argv) > 3 else "1365x850").split("x"))

# (기능 ID, 경로, 기대 제목) — 기대 제목 None 이면 상세(제목이 데이터에 따라 바뀜): h1 이 있고 홈이 아닌지로 본다
F = [
    ("001", "", "오늘"), ("002", "my", "내 종목"), ("003", "my=radar", "내 종목"), ("004", "events", "사건"),
    ("005", "events=next", "사건"), ("006", "events=past", "사건"), ("007", "map", "지도"), ("008", "map=list", "지도"),
    ("009", "map=tools", "지도"), ("010", "find", "찾기"), ("011", "trust", "믿을 만한가"), ("012", "prod", "제품으로 찾기"),
    ("013", "@q", None), ("014", "co-sec", "삼성전자"), ("015", "@f", "사건 카드"), ("016", "vs=sec,skh", "나란히 보기"),
    ("017", "hidden", "기사 밖 연결 회사"), ("018", "am", "아침 브리핑"), ("019", "overlap", "내 종목 겹침 지도"),
    ("020", "fixes", "고친 기록"), ("021", "lead", "공시 전에 나왔나"), ("022", "quiet", "아직 조용한 연결 종목"),
    ("023", "us", "해외 → 한국"), ("024", "buzz", "시끄러운 곳"), ("025", "today", "오늘의 핵심"), ("026", "delta", "달라진 것"),
    ("027", "scan", "사이클 괴리 스캐너"), ("028", "track", "성적표"), ("029", "cases", "닮은 과거 · 성적표"),
    ("030", "lib", "사건 도서관"), ("031", "@ev", "사건 카드"), ("032", "calendar", "캘린더"), ("033", "about", "이 화면에 대해"),
    ("034", "terms", "용어 풀이"), ("035", "next", "다음 차례"), ("036", "cal", "다가오는 일정"), ("037", "issues", "사건"),
    ("038", "@i", None), ("039", "season", "실적 시즌"), ("040", "heat", "산업 온도계"), ("041", "cycle", "사이클 지표"),
    ("042", "month", "산업별 핵심 흐름"), ("043", "outlook", "2027 전망 추적"), ("044", "themes", "테마"), ("045", "@theme", "테마"),
    ("046", "ind", "지표 보드"), ("047", "money", "AI 돈의 순환"), ("048", "react", "시장이 다르게 본 소식"), ("049", "ask", "묻기"),
    ("050", "whatif", "만약에"), ("051", "link", "두 회사 잇기"), ("052", "graph", "거꾸로 찾기"), ("053", "deals", "수주·투자"),
    ("054", "own", "지분·자사주"), ("055", "aux", "최근 공시·보도자료"), ("056", "screen", "조건 검색"), ("057", "MAP2", None),
]
# 상세 화면 링크를 얻을 목록 화면과 링크 앞머리
HARVEST = {"@q": ("events", "#q="), "@f": ("", "#f-"), "@ev": ("lib", "#ev="), "@i": ("issues", "#i-"), "@theme": ("themes", "#theme=")}
BAD = ("불러오는 중", "불러오지 못했습니다")

handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=root)
handler.log_message = lambda *a: None
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = "http://127.0.0.1:%d/" % srv.server_address[1]

rows, errs, miss = [], [], []
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    ctx = b.new_context(viewport={"width": vw, "height": vh}, timezone_id="Asia/Seoul")
    ctx.route("**/*", lambda r: r.continue_() if r.request.url.startswith(base) else r.abort())
    pg = ctx.new_page()
    pg.on("pageerror", lambda e: errs.append(str(e)[:200]))
    pg.on("response", lambda r: miss.append(r.url.replace(base, "")) if r.status == 404 and r.url.startswith(base) else None)
    pg.goto(base + "v2.html")
    pg.wait_for_function("document.getElementById('view') && !/불러오는 중입니다/.test(document.getElementById('view').innerText)", timeout=90000)

    def go(h):
        pg.evaluate("h => { location.hash = h; }", h)
        pg.wait_for_timeout(250)
        try:
            pg.wait_for_function("() => !/불러오는 중/.test(document.getElementById('view').innerText)", timeout=20000)
        except Exception:
            pass
        pg.wait_for_timeout(250)

    def harvest(key):
        lst, pre = HARVEST[key]
        go(lst)
        return pg.evaluate("pre => { var a = document.querySelector('#view a[href^=\"' + pre + '\"]'); return a ? a.getAttribute('href').slice(1) : null; }", pre)

    for fid, path, want in F:
        e0, m0 = len(errs), len(miss)
        if path == "MAP2":                                   # 지도 iframe 안의 사건 전파 (map2.html)
            mp = ctx.new_page()
            mp.on("pageerror", lambda e: errs.append("map2: " + str(e)[:200]))
            mp.goto(base + "map2.html#/")
            mp.wait_for_timeout(4000)
            txt = mp.evaluate("document.body.innerText")
            ok = len(txt) > 200 and len(errs) == e0
            rows.append({"feature_id": "HEF-T01-UI-" + fid, "route": "map2.html#/", "expected_title": "(지도)", "title": mp.title(),
                         "chars": len(txt), "pageerrors": len(errs) - e0, "404": len(miss) - m0, "result": "PASS" if ok else "FAIL"})
            mp.close()
            continue
        if path.startswith("@"):
            path = harvest(path) or ""
            if not path:
                rows.append({"feature_id": "HEF-T01-UI-" + fid, "route": "(목록에 링크 없음)", "expected_title": want, "title": "",
                             "chars": 0, "pageerrors": 0, "404": 0, "result": "FAIL"})
                continue
        go(path)
        ttl = pg.evaluate("document.getElementById('ttl').textContent")
        txt = pg.evaluate("document.getElementById('view').innerText")
        has_h1 = pg.evaluate("!!document.querySelector('#view h1')")
        if path == "map":                                    # 지도 탭 본문은 map2 iframe — iframe 안이 그려졌는지
            pg.wait_for_timeout(3000)
            txt = pg.evaluate("""() => { var f = document.querySelector('iframe[src*="map2"]');
                return f && f.contentDocument && f.contentDocument.body ? f.contentDocument.body.innerText : ''; }""")
        title_ok = (ttl == want) if want is not None else (has_h1 and path != "")
        if path == "":
            title_ok = ttl == want and not has_h1 or ttl == want            # 홈은 탭 이름
        body_ok = len(txt) >= 40 and not any(bad in txt[:200] for bad in BAD)
        ok = title_ok and body_ok and len(errs) == e0 and len(miss) == m0
        rows.append({"feature_id": "HEF-T01-UI-" + fid, "route": "v2.html#" + path, "expected_title": want if want is not None else "(상세·h1)",
                     "title": ttl, "chars": len(txt), "pageerrors": len(errs) - e0, "404": len(miss) - m0, "result": "PASS" if ok else "FAIL"})
    # 35개 산업: 산업 화면 제목 = config/chains.json 제목
    chains = json.load(open(os.path.join(root, "config/chains.json"), encoding="utf-8"))["chains"]
    ind = []
    for c in chains:
        e0, m0 = len(errs), len(miss)
        go(c["id"])
        ttl = pg.evaluate("document.getElementById('ttl').textContent")
        txt = pg.evaluate("document.getElementById('view').innerText")
        ok = ttl == c["title"] and len(txt) >= 40 and len(errs) == e0 and len(miss) == m0
        ind.append({"id": c["id"], "title": c["title"], "shown": ttl, "chars": len(txt), "result": "PASS" if ok else "FAIL"})
    b.close()
srv.shutdown()
out = os.path.join(os.path.dirname(os.path.abspath(root.rstrip("/"))), "feature57_%s.csv" % label)
with open(out, "w", newline="", encoding="utf-8") as fh:
    w = csv.DictWriter(fh, fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows)
with open(out.replace(".csv", "_industries.csv"), "w", newline="", encoding="utf-8") as fh:
    w = csv.DictWriter(fh, fieldnames=list(ind[0]))
    w.writeheader()
    w.writerows(ind)
print(label, json.dumps({"viewport": "%dx%d" % (vw, vh), "features_pass": sum(r["result"] == "PASS" for r in rows), "features": len(rows),
                         "fail": [r["feature_id"][-3:] + ":" + r["route"] + ":" + r["title"] for r in rows if r["result"] != "PASS"],
                         "industries_pass": sum(r["result"] == "PASS" for r in ind), "industries": len(ind),
                         "pageerrors": errs[:5], "404": sorted(set(miss))[:10], "csv": out}, ensure_ascii=False))
