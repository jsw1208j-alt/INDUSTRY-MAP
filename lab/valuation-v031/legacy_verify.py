"""Compare the supplied original v0.3 executable against its own archived outputs.
Usage: python legacy_verify.py /path/to/unpacked/HANDARI_Valuation_v03_LAB
Uses the supplied LAB's own requirements and tests. Never rewrites its inputs.
"""
import json
from pathlib import Path
import subprocess
import sys

def run(lab, *args):
    return subprocess.run([sys.executable, *args], cwd=lab, text=True, check=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)

def main():
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python legacy_verify.py UNPACKED_ORIGINAL_V03_LAB")
    lab = Path(sys.argv[1]).resolve()
    for name in ("tes_filing", "tes_simulation"):
        payload = json.loads(run(lab, "model.py", f"examples/{name}.json").stdout)
        archive = json.loads((lab / "outputs" / f"{name}.json").read_text(encoding="utf-8"))
        if payload != archive:
            raise SystemExit(f"Archived output changed: {name}")
        print(name, payload["status"], payload.get("delta_range"))
    tests = run(lab, "-m", "unittest", "-v")
    print(tests.stderr.strip())

if __name__ == "__main__":
    main()
