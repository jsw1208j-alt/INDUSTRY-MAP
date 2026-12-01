"""금감원 재무정보 일괄다운로드 → 원본 zip 보관 + manifest(파일명·생성시각·크기·sha256·받은 시각) + 형식 표본.
원본은 git 에 넣지 않는다 (research/m1/raw/ 는 .gitignore). Actions 아티팩트로 올린다."""
import hashlib, io, json, re, time, urllib.request, zipfile, datetime as dt
from pathlib import Path
BASE = "https://opendart.fss.or.kr"
UA = {"User-Agent": "Mozilla/5.0 (research; handari)"}
RAW = Path("research/m1/raw"); OUT = Path("research/m1/out")

import http.cookiejar
JAR = http.cookiejar.CookieJar()
OPENER = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(JAR))
HDR = dict(UA, **{"Referer": BASE + "/disclosureinfo/fnltt/dwld/main.do",
                  "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                  "Accept-Language": "ko-KR,ko;q=0.9"})


def get(url, tries=3):
    """세션 쿠키(main.do 방문)와 Referer 를 붙여 받는다. zip 이 아니면 응답 앞부분을 오류로 남긴다"""
    last = None
    for i in range(tries):
        try:
            with OPENER.open(urllib.request.Request(url, headers=HDR), timeout=300) as r:
                return r.read()
        except Exception as e:
            last = e; time.sleep(10 * (i + 1))
    raise RuntimeError("%s: %s" % (url, last))

def listing():
    get(BASE + "/disclosureinfo/fnltt/dwld/main.do")            # 세션 쿠키
    t = get(BASE + "/disclosureinfo/fnltt/dwld/list.do?year=2024").decode("utf-8", "ignore")
    rows = re.findall(r"download_ext002\('(\d{4})','(\w+)',\s*'(\w+)',\s*'([\w.]+\.zip)'\)", t)
    return sorted(set(rows))

def main(job):
    RAW.mkdir(parents=True, exist_ok=True)
    kinds = set(job.get("statements", ["BS", "PL", "CF"]))
    files = [r for r in listing() if r[2] in kinds]
    print("목록", len(files))
    man, t0 = [], time.monotonic()
    for y, rep, st, fn in files:
        p = RAW / fn
        if not p.exists():
            p.write_bytes(get(BASE + "/cmm/downloadFnlttZip.do?fl_nm=" + fn))
        b = p.read_bytes()
        m = re.match(r"(\d{4})_(\dQ)_(\w+)_(\d{14})\.zip", fn)
        rec = {"file": fn, "year": y, "report": rep, "stmt": st, "q": m.group(2), "generated": m.group(4),
               "bytes": len(b), "sha256": hashlib.sha256(b).hexdigest(),
               "fetched_at": dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec="seconds")}
        try:
            z = zipfile.ZipFile(io.BytesIO(b))
            rec["members"] = [(i.filename, i.file_size) for i in z.infolist()]
        except Exception as e:
            rec["error"] = "zip: %s" % e
            rec["body"] = b[:1000].decode("utf-8", "ignore")
            p.unlink()                                           # 다음 실행에서 다시 받게
            if job.get("stop_on_error", True):
                man.append(rec); break
        man.append(rec)
        print(fn, len(b), "%.0fs" % (time.monotonic() - t0))
    (OUT / "bulk_manifest.json").write_text(json.dumps(man, ensure_ascii=False, indent=1), encoding="utf-8")
    # 형식 표본: 통계표마다 가장 오래된 것·가장 최근 것의 첫 줄들
    sample = {}
    for st in sorted(kinds):
        for rec in [r for r in man if r["stmt"] == st and "members" in r][::max(1, len([r for r in man if r["stmt"] == st]) // 3)]:
            z = zipfile.ZipFile(RAW / rec["file"])
            for name, _ in rec["members"][:3]:
                raw = z.read(name)[:6000]
                for enc in ("utf-8", "cp949", "euc-kr"):
                    try:
                        txt = raw.decode(enc); break
                    except UnicodeDecodeError:
                        txt = None
                sample.setdefault(st, []).append({"file": rec["file"], "member": name, "enc": enc,
                                                  "lines": (txt or "").splitlines()[:6]})
    (OUT / "bulk_sample.json").write_text(json.dumps(sample, ensure_ascii=False, indent=1), encoding="utf-8")
    tot = sum(r["bytes"] for r in man)
    print("합계 %d개 %.1f MB, %.0f초" % (len(man), tot / 1e6, time.monotonic() - t0))
