"""화면 점검: 저장소 파일을 그대로 띄워(네트워크 서버 없이 Playwright 가로채기로) 유형별 화면을 찍는다."""
import asyncio, mimetypes, sys
from pathlib import Path
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[2]
BASE = "http://handari.local/"
OUT = Path("/tmp/shots"); OUT.mkdir(exist_ok=True)


async def serve(route):
    url = route.request.url
    if not url.startswith(BASE):
        return await route.abort()
    rel = url[len(BASE):].split("?")[0].split("#")[0] or "v2.html"
    f = ROOT / rel
    if not f.is_file():
        return await route.fulfill(status=404, body="")
    ct = mimetypes.guess_type(str(f))[0] or "application/octet-stream"
    await route.fulfill(status=200, body=f.read_bytes(), headers={"content-type": ct})


async def main(plan):
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome")
        ctx = await b.new_context(viewport={"width": int(__import__("os").environ.get("VW", "390")), "height": 844})
        await ctx.route("**/*", serve)
        pg = await ctx.new_page()
        errs = []
        pg.on("pageerror", lambda e: errs.append("pageerror: " + str(e)))
        pg.on("console", lambda m: errs.append("console: " + m.text) if m.type == "error" else None)
        for name, setup, hash_, wait in plan:
            if setup is not None:
                await pg.goto(BASE + "v2.html")
                await pg.evaluate(setup)
            await pg.goto(BASE + "v2.html#" + hash_)
            await pg.wait_for_timeout(wait)
            await pg.screenshot(path=str(OUT / (name + ".png")), full_page=True)
            print(name, await pg.evaluate("document.body.scrollHeight"))
        print("errors:", errs[:20])
        await b.close()

if __name__ == "__main__":
    D = "localStorage.clear(); localStorage.setItem('v2.watch', JSON.stringify(['skh','hanmi','sec'])); localStorage.setItem('v2.fav', JSON.stringify(['hbm','battery']));"
    T = lambda k: D + "localStorage.setItem('v2.type','" + k + "');"
    plan = [("onb", "localStorage.clear()", "", 5000),
            ("home_beg", T("beginner"), "", 5000), ("home_daily", T("daily"), "", 5000), ("home_pro", T("pro"), "", 5000),
            ("fact_daily", T("daily"), "f-" + sys.argv[1], 5000), ("fact_beg", T("beginner"), "f-" + sys.argv[1], 4000),
            ("events", None, "events", 3000), ("events_next", None, "events=next", 3000), ("map", None, "map", 6000), ("map_list", None, "map=list", 2500),
            ("find", None, "find", 2500), ("screen", None, "screen", 4000), ("trust", None, "trust", 2000), ("my", None, "my", 4000), ("prod", None, "prod=ev", 2500), ("issue", None, "i-" + sys.argv[2], 3000)]
    only = sys.argv[3:] 
    asyncio.run(main([x for x in plan if not only or x[0] in only]))
