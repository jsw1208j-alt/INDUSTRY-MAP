"""M1 데이터 연구 작업 실행기. job.json {"job": 이름, ...} → tools/m1/<이름>.py 의 main(job)"""
import importlib, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
job = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
Path("research/m1/out").mkdir(parents=True, exist_ok=True)
for name in job.get("jobs") or [job["job"]]:
    print("=== 작업", name)
    importlib.import_module(name).main(job)
