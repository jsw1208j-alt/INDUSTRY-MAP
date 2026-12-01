"""금감원 재무정보 일괄다운로드 페이지 구조 확인 (링크·스크립트만 출력)"""
import re, urllib.request, json
from pathlib import Path
UA = {"User-Agent": "Mozilla/5.0 (research; handari)"}

def get(url, data=None):
    req = urllib.request.Request(url, data=data, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.status, dict(r.headers), r.read()

def main(job):
    out = {}
    for url in job.get("urls", []):
        try:
            st, h, body = get(url)
            t = body.decode("utf-8", "ignore")
            out[url] = {"status": st, "type": h.get("Content-Type"), "len": len(body),
                        "links": sorted(set(re.findall(r"""(?:href|src|action)\s*=\s*["']([^"']+)["']""", t)))[:200],
                        "calls": sorted(set(re.findall(r"""[A-Za-z_]\w*\(\s*['"][^'"()]{3,120}['"](?:\s*,\s*['"][^'"()]{0,120}['"])*\s*\)""", t)))[:200],
                        "zip": sorted(set(re.findall(r"[\w./-]*\.zip", t)))[:100],
                        "forms": re.findall(r"<form[^>]*>", t)[:20],
                        "inputs": re.findall(r"<input[^>]*>", t)[:60],
                        "snippet": [t[max(0, m.start()-300):m.start()+300] for m in re.finditer("다운", t)][:8]}
        except Exception as e:
            out[url] = {"error": str(e)}
    Path("research/m1/out/probe_bulk.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    for u, v in out.items():
        print(u, v.get("status"), v.get("len"), v.get("error"))
