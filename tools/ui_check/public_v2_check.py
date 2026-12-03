"""출시판 후보(public/)에서 개인판 2 점검 (HEF-T01 F-002): 5탭 · 35산업 · 사건 일정 · 관심종목 저장 · 지도(map2) · 404 · pageerror.

    node build_public.mjs && python tools/ui_check/public_v2_check.py public
"""
import functools
import http.server
import json
import sys
import threading

from playwright.sync_api import sync_playwright

root = sys.argv[1]


class H(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(H, directory=root))
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = "http://127.0.0.1:%d/" % srv.server_address[1]
chains = [c["id"] for c in json.load(open(root + "/config/chains.json", encoding="utf-8"))["chains"]]
titles = {c["id"]: c["title"] for c in json.load(open(root + "/config/chains.json", encoding="utf-8"))["chains"]}
res = {}
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    for vp in [(1365, 850), (390, 844)]:
        tag = "%dx%d" % vp
        ctx = b.new_context(viewport={"width": vp[0], "height": vp[1]}, timezone_id="Asia/Seoul")
        ext = set()

        def route(r):
            if r.request.url.startswith(base):
                return r.continue_()
            ext.add(r.request.url.split("/")[2])
            return r.abort()
        ctx.route("**/*", route)
        pg = ctx.new_page()
        errs, missing = [], set()
        pg.on("pageerror", lambda e: errs.append(str(e)[:200]))
        pg.on("response", lambda r: missing.add(r.url.replace(base, "").split("?")[0]) if r.url.startswith(base) and r.status == 404 else None)
        out = {}
        pg.goto(base + "v2.html")
        pg.wait_for_timeout(4000)
        out["loaded"] = "파일을 불러오지 못했습니다" not in pg.evaluate("document.body.innerText")
        # 첫 설치 시트가 뜨면 닫기 (유형 고르기)
        pg.evaluate("try{localStorage.setItem('v2.type','daily')}catch(e){}")
        pg.goto(base + "v2.html"); pg.wait_for_timeout(3500)
        tabs = {}
        for t in ["home", "events", "map", "my", "find"]:
            pg.click('.tabs a[data-tab="%s"]' % t)
            pg.wait_for_timeout(2500)
            txt = pg.evaluate("document.body.innerText")
            cur = pg.evaluate("(document.querySelector('.tabs a[aria-current=\"page\"]')||{}).dataset ? document.querySelector('.tabs a[aria-current=\"page\"]').dataset.tab : ''")
            tabs[t] = {"current": cur == t, "chars": len(txt)}
        out["tabs"] = tabs
        # 지도 탭 안 map2 iframe
        pg.click('.tabs a[data-tab="map"]'); pg.wait_for_timeout(4000)
        fr = [f for f in pg.frames if "map2.html" in f.url]
        out["map2_iframe"] = bool(fr) and len(fr[0].evaluate("document.body.innerText")) > 500
        # 35개 산업
        ok = 0
        bad = []
        for cid in chains:
            pg.goto(base + "v2.html#ind=" + cid); pg.wait_for_timeout(700)
            if titles[cid] in pg.evaluate("document.body.innerText"):
                ok += 1
            else:
                bad.append(cid)
        out["industries"] = "%d/%d" % (ok, len(chains))
        out["industries_bad"] = bad
        # map2 직접 진입
        pg.goto(base + "map2.html"); pg.wait_for_timeout(3000)
        out["map2_direct_chars"] = len(pg.evaluate("document.body.innerText"))
        # 사건 일정
        pg.goto(base + "v2.html#calendar="); pg.wait_for_timeout(2500)
        out["calendar_chars"] = len(pg.evaluate("document.body.innerText"))
        # 관심종목 저장 → 새로고침 유지
        pg.evaluate("localStorage.setItem('v2.watch', JSON.stringify(['skh','sec']))")
        pg.goto(base + "v2.html#my"); pg.reload(); pg.wait_for_timeout(3000)
        out["watch_persist"] = pg.evaluate("localStorage.getItem('v2.watch')") == '["skh","sec"]' and "SK하이닉스" in pg.evaluate("document.body.innerText")
        # 검색
        pg.goto(base + "v2.html#find="); pg.wait_for_timeout(2000)
        out["google_in_dom"] = "news.google.com" in pg.content()
        out["pageerrors"] = errs
        out["404"] = sorted(missing)
        out["external_hosts_blocked"] = sorted(ext)
        res[tag] = out
        ctx.close()
    b.close()
srv.shutdown()
print(json.dumps(res, ensure_ascii=False, indent=1))
