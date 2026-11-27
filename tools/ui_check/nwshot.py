"""사건 탭 '앞으로 2주' 점검: 관심종목 있음/없음, 좁은 화면."""
import asyncio, os, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from qshot import main  # noqa: E402

if __name__ == "__main__":
    D = "localStorage.clear(); localStorage.setItem('v2.type','daily');"
    W = D + "localStorage.setItem('v2.watch', JSON.stringify(['skh','iljin','mrvl','vinatech']));"
    plan = [("nw_none", D, "events=next", 5000), ("nw_watch", W, "events=next", 5000), ("agenda", None, "agenda", 4000)]
    only = sys.argv[1:]
    asyncio.run(main([x for x in plan if not only or x[0] in only]))
