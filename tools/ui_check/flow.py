"""동작 점검: 첫 설치 → 유형 고르기(예시 크게 보기) → 산업 → 종목 → 오늘 탭, 따라가기 · 연습장 · 가설 노트 · 유형 바꾸기."""
import asyncio, sys
from playwright.async_api import async_playwright
sys.path.insert(0, __file__.rsplit("/", 1)[0])
from shot import serve, BASE, OUT


async def main(fid):
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome")
        ctx = await b.new_context(viewport={"width": 390, "height": 844})
        await ctx.route("**/*", serve)
        pg = await ctx.new_page()
        errs = []
        pg.on("pageerror", lambda e: errs.append("pageerror: " + str(e)))
        await pg.goto(BASE + "v2.html"); await pg.evaluate("localStorage.clear()"); await pg.reload()
        await pg.wait_for_timeout(5000)
        sh = pg.locator(".usheet")
        print("sheet visible:", await sh.is_visible())
        await pg.locator(".ucard .pv-l").nth(2).click()            # 전문 예시 크게 보기
        await pg.wait_for_timeout(500); await pg.screenshot(path=str(OUT / "f_big.png"))
        await pg.click("[data-us=pick-go]")                       # 전문으로 시작 → 산업 단계
        await pg.wait_for_timeout(300)
        await pg.click("[data-us=fav][data-k=hbm]"); await pg.click("[data-us=fav][data-k=battery]")
        await pg.screenshot(path=str(OUT / "f_fav.png"))
        await pg.click("[data-us=next]")
        await pg.wait_for_timeout(300)
        await pg.locator("[data-us=watch]").nth(0).click(); await pg.locator("[data-us=watch]").nth(1).click()
        await pg.screenshot(path=str(OUT / "f_watch.png"))
        await pg.click(".ush-cta [data-us=done]")
        await pg.wait_for_timeout(1500)
        print("after onboarding:", await pg.evaluate("[localStorage.getItem('v2.type'), localStorage.getItem('v2.fav'), localStorage.getItem('v2.watch'), document.getElementById('modebtn').textContent, document.body.className]"))
        await pg.screenshot(path=str(OUT / "f_home.png"))
        # 따라가기
        await pg.goto(BASE + "v2.html#events"); await pg.wait_for_timeout(1500)
        await pg.locator(".fbtn").first.click(); await pg.wait_for_timeout(500)
        print("follow:", await pg.evaluate("localStorage.getItem('v2.follow')"), await pg.locator(".fbtn.on").count())
        # 연습장
        await pg.goto(BASE + "v2.html#f-" + fid); await pg.wait_for_timeout(3000)
        n = await pg.locator("[data-x=prac]").count()
        if n:
            await pg.locator("[data-x=prac][data-k=u]").first.click(); await pg.wait_for_timeout(1500)
        print("prac buttons:", n, await pg.evaluate("localStorage.getItem('v2.prac')"))
        await pg.screenshot(path=str(OUT / "f_fact.png"), full_page=True)
        # 가설 노트
        await pg.goto(BASE + "v2.html#my=hypo"); await pg.wait_for_timeout(3000)
        await pg.fill("#hyq", "HBM 증설이 이어지면 한미반도체 수주가 늘 것"); await pg.press("#hyq", "Enter"); await pg.wait_for_timeout(1500)
        print("hypo:", await pg.evaluate("localStorage.getItem('v2.hypo')"))
        await pg.locator("#hypo").screenshot(path=str(OUT / "f_hypo.png"))
        # 유형 바꾸기
        await pg.goto(BASE + "v2.html#"); await pg.wait_for_timeout(1500)
        await pg.click("#modebtn"); await pg.wait_for_timeout(500)
        await pg.screenshot(path=str(OUT / "f_switch.png"))
        await pg.click("[data-us=pick][data-k=beginner]"); await pg.click(".ush-cta [data-us=pick-go]"); await pg.wait_for_timeout(1500)
        print("switched:", await pg.evaluate("[localStorage.getItem('v2.type'), document.getElementById('modebtn').textContent]"))
        # 지도 탭 안에서 회사 링크 → 한다리 화면으로
        await pg.goto(BASE + "v2.html#map"); await pg.wait_for_timeout(5000)
        fr = pg.frame_locator("#mapbox iframe")
        print("map iframe hback hidden:", await fr.locator(".hback").is_hidden())
        # CSV
        await pg.goto(BASE + "v2.html#screen"); await pg.wait_for_timeout(3000)
        await pg.locator("[data-sp]").first.click(); await pg.wait_for_timeout(800)
        async with pg.expect_download() as dl:
            await pg.click("[data-x=csv]")
        d = await dl.value
        path = await d.path()
        print("csv:", d.suggested_filename, open(path, encoding="utf-8-sig").read().splitlines()[:3])
        print("errors:", errs[:20])
        await b.close()

asyncio.run(main(sys.argv[1]))
