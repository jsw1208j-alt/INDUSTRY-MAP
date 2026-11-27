"""시장 질문 화면 점검: 질문 목록·카드·사건 탭 줄·오늘 탭 칸·회사/산업 표시를 유형별로 찍는다."""
import asyncio, os, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from shot import BASE, serve  # noqa: E402
from playwright.async_api import async_playwright

OUT = Path("/tmp/qshots"); OUT.mkdir(exist_ok=True)


async def main(plan):
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome")
        ctx = await b.new_context(viewport={"width": int(os.environ.get("VW", "390")), "height": 844})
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
            if setup is not None:
                await pg.reload()
            await pg.wait_for_timeout(wait)
            await pg.screenshot(path=str(OUT / (name + ".png")), full_page=True)
            print(name, await pg.evaluate("document.body.scrollHeight"))
        print("errors:", errs[:20])
        await b.close()

if __name__ == "__main__":
    D = "localStorage.clear(); localStorage.setItem('v2.watch', JSON.stringify(['skh','hanmi','kbfg','hdec'])); localStorage.setItem('v2.fav', JSON.stringify(['hbm']));"
    T = lambda k: D + "localStorage.setItem('v2.type','" + k + "');"
    plan = [("q_list", T("daily"), "q", 4000), ("q_rate_daily", None, "q=rate", 4000), ("q_semi_daily", None, "q=semi", 4000),
            ("q_china_beg", T("beginner"), "q=china", 4000), ("q_pf_pro", T("pro"), "q=pf", 4000),
            ("events_now", T("daily"), "events", 4000), ("home_beg", T("beginner"), "", 5000), ("home_daily", T("daily"), "", 5000), ("home_pro", T("pro"), "", 5000),
            ("co_skh", T("daily"), "co-skh", 5000), ("chain_hbm", None, "hbm", 4000), ("my", None, "my", 4000)]
    only = sys.argv[1:]
    asyncio.run(main([x for x in plan if not only or x[0] in only]))
