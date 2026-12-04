"""F-004 Chromium 점검: 산업 개수는 그대로 두고 이름만 바꾼 뒤 10분 자동 갱신이 반영되는지 (HEF-T01).
+ updated 는 같고 내용만 바뀐 자료도 다시 그리는지 (재감사 v1.2 반례).

저장소 사본에서만 돌린다 (config/chains.json 을 잠시 바꿨다가 되돌림):
    git worktree add /tmp/rc HEAD && python tools/ui_check/refresh_check.py /tmp/rc new
"""
import functools
import http.server
import json
import os
import sys
import threading

from playwright.sync_api import sync_playwright

root, label = sys.argv[1], sys.argv[2]
handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=root)
handler.log_message = lambda *a: None
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = "http://127.0.0.1:%d/" % srv.server_address[1]
cp = os.path.join(root, "config/chains.json")
orig = open(cp, encoding="utf-8").read()
dp = os.path.join(root, "data/digest.json")
orig_d = open(dp, encoding="utf-8").read()


def set_title(t):
    d = json.loads(orig)
    d["chains"][0]["title"] = t
    open(cp, "w", encoding="utf-8").write(json.dumps(d, ensure_ascii=False))


res = {}
errors = []
try:
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
        ctx = b.new_context(viewport={"width": 1365, "height": 850}, timezone_id="Asia/Seoul")
        ctx.route("**/*", lambda r: r.continue_() if r.request.url.startswith(base) else r.abort())
        pg = ctx.new_page()
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.clock.install()
        pg.goto(base + "v2.html#ind=money")
        pg.wait_for_function("document.body.innerText.includes('AI 돈의 순환')", timeout=60000)
        n0 = pg.evaluate("JSON.parse(localStorage.getItem('x')||'0')")
        # 1) 같은 개수, 이름만 변경 → 10분 뒤 반영되는가
        set_title("AI 돈의 순환ZZ1")
        pg.clock.run_for("10:05")
        try:
            pg.wait_for_function("document.body.innerText.includes('AI 돈의 순환ZZ1')", timeout=15000)
            res["same_count_rename_refreshes"] = True
        except Exception:
            res["same_count_rename_refreshes"] = False
        # 2) 입력 중에는 갱신 유예, 입력이 끝난 다음 주기에 반영
        pg.evaluate("""() => { var i = document.createElement('input'); i.id = 'zzinp'; document.body.appendChild(i); i.focus(); }""")
        set_title("AI 돈의 순환ZZ2")
        pg.clock.run_for("10:05")
        pg.wait_for_timeout(3000)
        res["deferred_while_typing"] = not pg.evaluate("document.body.innerText.includes('AI 돈의 순환ZZ2')")
        pg.evaluate("document.getElementById('zzinp').blur()")
        pg.clock.run_for("10:05")
        try:
            pg.wait_for_function("document.body.innerText.includes('AI 돈의 순환ZZ2')", timeout=15000)
            res["applied_after_typing"] = True
        except Exception:
            res["applied_after_typing"] = False
        # 3) 아무것도 안 바뀌면 화면을 다시 그리지 않는다 (스크롤 유지 대신 DOM 노드 동일성으로 확인)
        pg.evaluate("window.__marker = document.querySelector('main, #view, body').firstElementChild")
        pg.clock.run_for("10:05")
        pg.wait_for_timeout(3000)
        res["no_rerender_when_unchanged"] = pg.evaluate("window.__marker === document.querySelector('main, #view, body').firstElementChild")
        # 4) HEF-T01 F-004 보완: updated 는 그대로, 내용만 바뀐 자료 → 다음 주기에 다시 그린다 (재감사 v1.2 반례)
        d = json.loads(orig_d)
        d["zz_refresh_probe"] = 1                      # updated 는 손대지 않음
        open(dp, "w", encoding="utf-8").write(json.dumps(d, ensure_ascii=False))
        pg.evaluate("window.__marker = document.querySelector('main, #view, body').firstElementChild")
        pg.clock.run_for("10:05")
        pg.wait_for_timeout(3000)
        res["same_updated_content_change_rerenders"] = not pg.evaluate("window.__marker === document.querySelector('main, #view, body').firstElementChild")
        b.close()
finally:
    open(cp, "w", encoding="utf-8").write(orig)
    open(dp, "w", encoding="utf-8").write(orig_d)
    srv.shutdown()
res["pageerrors"] = errors
print(label, json.dumps(res, ensure_ascii=False))
