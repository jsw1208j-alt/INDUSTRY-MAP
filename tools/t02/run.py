"""HEF-T02 연구 작업 실행기 (research/t02-pit 브랜치 전용, 제품 코드·main 과 무관).

research/t02/job.json {"jobs": [이름, ...]} → 이 파일의 job_<이름>(job) 을 차례로 돈다.
결과는 research/t02/out/ (작은 JSON 만, git 에 올림). 원본 응답은 research/t02/raw/ (git 밖, Actions 아티팩트).

  price_basis   : 네이버 차트가 수정주가인지 비수정인지 — 분할 날짜가 확실한 종목 표본 (10회 이하)
  xbrl_sample   : DART 원본 XBRL 표본 시험 (CEO 승인 2026-12-02, 150회 이하)
                  ① 2012~2014 정기보고서 공시 목록 ② 2014 분기 원본 ③ 정정 전 원본 ④ 2015 분기 원본
                  잰 것: 원본 확보율 · 파싱 가능률 · 정정 전/후 값 차이 · 응답 크기

DART_API_KEY 는 환경 변수로만 받고 어디에도 쓰지 않는다.
"""
import datetime as dt
import gzip
import hashlib
import io
import json
import os
import random
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

OUT = Path("research/t02/out")
RAW = Path("research/t02/raw")
UA = "Mozilla/5.0 (HANDARI research t02)"
DART = "https://opendart.fss.or.kr/api/"


def now():
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec="seconds")


def fetch(url, timeout=40):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": "https://finance.naver.com/"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def save(name, obj):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


# ───────────────────────── price_basis
# 분할 날짜가 공개적으로 확실한 종목. ratio = 분할 전 1주가 분할 뒤 몇 주가 됐나
SPLITS = [
    {"id": "sec", "src": "kr", "code": "005930", "date": "2018-05-04", "ratio": 50},     # 삼성전자 50:1 액면분할
    {"id": "kakao", "src": "kr", "code": "035720", "date": "2021-04-15", "ratio": 5},    # 카카오 5:1
    {"id": "nvda", "src": "us", "code": "NVDA.O", "date": "2024-06-10", "ratio": 10},    # 엔비디아 10:1
    {"id": "aapl", "src": "us", "code": "AAPL.O", "date": "2020-08-31", "ratio": 4},     # 애플 4:1
    {"id": "tsla", "src": "us", "code": "TSLA.O", "date": "2022-08-25", "ratio": 3},     # 테슬라 3:1
]


def naver_kr(code, count):
    body = fetch("https://fchart.stock.naver.com/sise.nhn?symbol=%s&timeframe=day&count=%d&requestType=0" % (code, count))
    text = body.decode("euc-kr", "ignore")
    out = {}
    for m in re.finditer(r'data="(\d{8})\|[^|]*\|[^|]*\|[^|]*\|([\d.]+)\|', text):
        d = m.group(1)
        out["%s-%s-%s" % (d[:4], d[4:6], d[6:])] = float(m.group(2))
    return out, hashlib.sha256(body).hexdigest(), len(body)


def naver_us(code, start, end):
    """tools/prices.py fetch_naver_foreign 과 같은 주소·해석"""
    url = ("https://api.stock.naver.com/chart/foreign/item/%s/day?startDateTime=%s0000&endDateTime=%s2359"
           % (urllib.parse.quote(code), start.replace("-", ""), end.replace("-", "")))
    body = fetch(url)
    d = json.loads(body.decode("utf-8"))
    if isinstance(d, dict):
        d = d.get("priceInfos") or []
    out = {}
    for x in d or []:
        ld, c = str(x.get("localDate") or ""), x.get("closePrice")
        if re.fullmatch(r"\d{8}", ld) and isinstance(c, (int, float)) and c > 0:
            out["%s-%s-%s" % (ld[:4], ld[4:6], ld[6:])] = float(c)
    return out, hashlib.sha256(body).hexdigest(), len(body)


def job_price_basis(job):
    res, calls = [], 0
    for s in SPLITS:
        if calls >= int(job.get("max_price_calls", 10)):
            break
        day = dt.date.fromisoformat(s["date"])
        a, b = (day - dt.timedelta(days=20)).isoformat(), (day + dt.timedelta(days=20)).isoformat()
        try:
            calls += 1
            if s["src"] == "kr":
                count = (dt.date.today() - day).days + 60
                ser, h, n = naver_kr(s["code"], count)
            else:
                ser, h, n = naver_us(s["code"], a, b)
        except Exception as e:  # noqa: BLE001
            res.append(dict(s, error=type(e).__name__ + ": " + str(e)[:120]))
            continue
        before = [ser[d] for d in sorted(ser) if a <= d < s["date"]][-3:]
        after = [ser[d] for d in sorted(ser) if s["date"] <= d <= b][:3]
        r = dict(s, n_points=len(ser), sha256=h, bytes=n, before=before, after=after)
        if before and after:
            jump = after[0] / before[-1]
            r["jump"] = round(jump, 4)
            # 비수정이면 분할일에 1/ratio 근처로 떨어지고, 수정이면 1 근처
            r["basis"] = "raw(비수정)" if abs(jump * s["ratio"] - 1) < 0.25 else ("adjusted(수정)" if 0.7 < jump < 1.4 else "판정 불가")
        else:
            r["basis"] = "자료 없음"
        res.append(r)
    save("price_basis.json", {"at": now(), "calls": calls, "rows": res})
    for r in res:
        print(r.get("id"), r.get("src"), r.get("basis"), r.get("jump"), r.get("error", ""))


# ───────────────────────── xbrl_sample
REPRT = {".03": "11013", ".06": "11012", ".09": "11014", ".12": "11011"}


def reprt_of(name):
    m = re.search(r"\((\d{4})(\.\d{2})\)", name or "")
    return (m.group(1), REPRT.get(m.group(2))) if m else (None, None)


def m1_file(path):
    return subprocess.run(["git", "show", "origin/research/m1-data:" + path], capture_output=True, check=True).stdout


class Dart:
    def __init__(self, key, cap):
        self.key, self.cap, self.calls, self.last = key, cap, 0, 0.0

    def raw(self, endpoint, **p):
        if self.calls >= self.cap:
            raise RuntimeError("호출 상한 %d 도달" % self.cap)
        wait = 0.3 - (time.time() - self.last)
        if wait > 0:
            time.sleep(wait)
        p["crtfc_key"] = self.key
        self.calls += 1
        self.last = time.time()
        try:
            return fetch(DART + endpoint + "?" + urllib.parse.urlencode(p), timeout=90)
        except Exception as e:  # noqa: BLE001  (키가 섞인 URL 은 남기지 않는다)
            raise RuntimeError("%s 실패: %s" % (endpoint, type(e).__name__)) from None


def xbrl_facts(zbytes, year, rc):
    """원본 XBRL zip → {파일 수, 인스턴스 여부, 매출·영업이익(연결, 그 보고 기간 누적 또는 3개월) 값}"""
    out = {"files": 0, "instance": False, "rev": None, "op": None, "contexts": 0}
    try:
        z = zipfile.ZipFile(io.BytesIO(zbytes))
    except zipfile.BadZipFile:
        # 오류 응답은 XML/JSON 상태 코드
        m = re.search(rb"<status>(\d+)</status>|\"status\"\s*:\s*\"(\d+)\"", zbytes[:400])
        out["status"] = (m.group(1) or m.group(2)).decode() if m else "not_zip"
        return out
    names = z.namelist()
    out["files"] = len(names)
    inst = [n for n in names if n.lower().endswith(".xbrl")]
    if not inst:
        return out
    out["instance"] = True
    root = ET.fromstring(z.read(inst[0]))
    ns_x = "{http://www.xbrl.org/2003/instance}"
    end = {"11013": "03-31", "11012": "06-30", "11014": "09-30", "11011": "12-31"}[rc]
    ctx = {}
    for c in root.iter(ns_x + "context"):
        cid = c.get("id")
        per = c.find(ns_x + "period")
        seg = c.find(ns_x + "entity/" + ns_x + "segment")
        dims = [m.text or "" for m in (seg.iter() if seg is not None else []) if m.tag.endswith("explicitMember")]
        sd = per.findtext(ns_x + "startDate") if per is not None else None
        ed = per.findtext(ns_x + "endDate") if per is not None else None
        ctx[cid] = (sd, ed, dims)
    out["contexts"] = len(ctx)
    want_end = "%s-%s" % (year, end)

    def pick(local_names):
        best = None
        for el in root:
            tag = el.tag.split("}")[-1]
            if tag not in local_names:
                continue
            sd, ed, dims = ctx.get(el.get("contextRef"), (None, None, []))
            if ed != want_end or not sd:
                continue
            sep = any("Separate" in d for d in dims)
            other = [d for d in dims if "Consolidated" not in d and "Separate" not in d]
            if other:
                continue
            try:
                v = float(el.text)
            except (TypeError, ValueError):
                continue
            months = (dt.date.fromisoformat(ed) - dt.date.fromisoformat(sd)).days
            cand = {"v": v, "start": sd, "end": ed, "days": months, "scope": "OFS" if sep else "CFS"}
            # 연결 우선, 3개월(또는 연간) 우선
            key = (cand["scope"] == "CFS", cand["days"] < 100 or rc == "11011")
            if best is None or key > best[0]:
                best = (key, cand)
        return best[1] if best else None
    out["rev"] = pick({"Revenue", "Revenues", "RevenueFromContractsWithCustomers"})
    out["op"] = pick({"OperatingIncomeLoss"})
    return out


def job_xbrl_sample(job):
    key = os.environ.get("DART_API_KEY")
    if not key:
        print("DART_API_KEY 없음 — 건너뜀")
        return
    cap = int(job.get("max_calls", 150))
    d = Dart(key, cap)
    info = json.loads(m1_file("research/m1/out/company_info.json"))
    fil = json.loads(m1_file("research/m1/out/filings_periodic.json"))
    corr = {k: sum(1 for r in v if "정정" in r[2]) for k, v in fil.items()}
    fin_skip = {"kbfg", "meritz", "kiwoom", "koreanre", "hanwhalife"}      # 금융업(IFRS17 등)은 일반 모형 밖 → 표본에서 뺌
    risk = [k for k, _ in sorted(corr.items(), key=lambda x: -x[1]) if k not in fin_skip and k in info][:10]
    rng = random.Random(int(job.get("seed", 20261202)))
    rest = sorted(k for k in info if k not in risk and k not in fin_skip and info[k].get("acc_mt") == "12")
    rand = rng.sample(rest, 10)
    RAW.mkdir(parents=True, exist_ok=True)
    rows = []
    for grp, cos in (("risk", risk), ("random", rand)):
        for cid in cos:
            cc = info[cid]["corp_code"]
            r = {"id": cid, "group": grp, "corrections": corr.get(cid, 0), "est_dt": info[cid].get("est_dt"), "items": []}
            # ① 2012~2014 정기보고서 목록
            try:
                body = d.raw("list.json", corp_code=cc, bgn_de="20120101", end_de="20141231", pblntf_ty="A", page_count=100)
                lst = json.loads(body.decode("utf-8"))
                r["list_status"] = lst.get("status")
                old = [(x["rcept_no"], x["report_nm"]) for x in lst.get("list") or []]
            except Exception as e:  # noqa: BLE001
                r["list_status"] = "ERR " + str(e)[:80]
                old = []
            r["list_2012_2014"] = len(old)
            targets = []
            for rno, nm in old:                                   # ② 2014 분기 원본 (정정본 제외) 최대 3
                y, rc = reprt_of(nm)
                if y == "2014" and rc in ("11013", "11012", "11014") and "정정" not in nm:
                    targets.append(("2014_quarter", rno, y, rc, nm))
            targets = targets[:3]
            hist = fil.get(cid) or []
            by_period = {}
            for rno, day, nm in hist:
                y, rc = reprt_of(nm)
                if y and rc:
                    by_period.setdefault((y, rc), []).append((rno, day, nm))
            pre = []                                              # ③ 정정 전 원본 최대 2 (정정이 있는 기간의 원본)
            for (y, rc), lst in sorted(by_period.items(), reverse=True):
                if any("정정" in x[2] for x in lst):
                    orig = [x for x in lst if "정정" not in x[2]]
                    if orig:
                        pre.append(("pre_correction", orig[0][0], y, rc, orig[0][2]))
            targets += pre[:2]
            q15 = [x for (y, rc), lst in by_period.items() if y == "2015" and rc != "11011" for x in lst if "정정" not in x[2]]
            if q15:                                               # ④ 2015 분기 원본 1
                x = sorted(q15)[0]
                targets.append(("2015_quarter", x[0], "2015", reprt_of(x[2])[1], x[2]))
            for kind, rno, y, rc, nm in targets:
                it = {"kind": kind, "rcept_no": rno, "report": nm, "year": y, "reprt_code": rc}
                try:
                    z = d.raw("fnlttXbrl.xml", rcept_no=rno, reprt_code=rc)
                    it["bytes"] = len(z)
                    it["sha256"] = hashlib.sha256(z).hexdigest()
                    (RAW / ("%s_%s.zip" % (cid, rno))).write_bytes(z)
                    it.update(xbrl_facts(z, y, rc))
                except Exception as e:  # noqa: BLE001
                    it["error"] = str(e)[:120]
                r["items"].append(it)
                if d.calls >= cap:
                    break
            rows.append(r)
            print(cid, grp, "목록", r["list_2012_2014"], "원본", len(r["items"]), "호출 누계", d.calls)
            if d.calls >= cap:
                break
        if d.calls >= cap:
            break
    # 정정 전/후 비교: M1 fshist(정정본 값)와 원본 XBRL 값
    for r in rows:
        try:
            fh = json.loads(gzip.decompress(m1_file("research/m1/out/fshist/%s.json.gz" % r["id"])))
        except Exception:  # noqa: BLE001
            fh = None
        r["fshist"] = bool(fh)
        for it in r["items"]:
            if it["kind"] != "pre_correction" or not fh:
                continue
            it["fshist_hint"] = "비교는 로컬 분석 단계에서 (fshist 구조별 키 매핑 필요)"
    items = [it for r in rows for it in r["items"]]
    summ = {
        "calls": d.calls, "companies": len(rows),
        "list_ok": sum(1 for r in rows if r.get("list_status") in ("000", "013")),
        "list_2014_quarter_found": sum(1 for r in rows if any(i["kind"] == "2014_quarter" for i in r["items"])),
        "xbrl_requested": len(items),
        "xbrl_zip": sum(1 for i in items if i.get("files")),
        "xbrl_instance": sum(1 for i in items if i.get("instance")),
        "rev_found": sum(1 for i in items if i.get("rev")),
        "op_found": sum(1 for i in items if i.get("op")),
        "by_kind": {},
    }
    for i in items:
        k = summ["by_kind"].setdefault(i["kind"], {"n": 0, "zip": 0, "instance": 0, "rev": 0, "op": 0, "status": {}})
        k["n"] += 1
        k["zip"] += bool(i.get("files"))
        k["instance"] += bool(i.get("instance"))
        k["rev"] += bool(i.get("rev"))
        k["op"] += bool(i.get("op"))
        if i.get("status") or i.get("error"):
            s = i.get("status") or "error"
            k["status"][s] = k["status"].get(s, 0) + 1
    save("xbrl_sample.json", {"at": now(), "seed": int(job.get("seed", 20261202)), "risk": risk, "random": rand,
                              "summary": summ, "rows": rows})
    print(json.dumps(summ, ensure_ascii=False))


# ───────────────────────── shares_hist (HEF-T01 F-003 첫 수집)
def job_shares_hist(job):
    """hef-t01/f003-shares 브랜치의 tools/shares_hist.py 로 첫 이력을 받아 research/t02/out/shares_hist.json 에 둔다"""
    br = job.get("shares_branch", "hef-t01/f003-shares")
    subprocess.run(["git", "fetch", "--depth=1", "origin", br], check=True)
    subprocess.run(["git", "checkout", "FETCH_HEAD", "--", "tools/shares_hist.py", "build_cards.py"], check=True)
    seed = OUT / "shares_hist.json"                     # 지난 수집 결과에 이어 받는다
    if seed.exists():
        Path("data/pit").mkdir(parents=True, exist_ok=True)
        Path("data/pit/shares_hist.json").write_bytes(seed.read_bytes())
    args = [sys.executable, "-u", "tools/shares_hist.py", "--years", job.get("years", "2023-2026"),
            "--max-calls", str(job.get("max_share_calls", 8500))] + (job.get("shares_args") or [])
    subprocess.run(args, check=True)
    src = Path("data/pit/shares_hist.json")
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "shares_hist.json").write_bytes(src.read_bytes())
    d = json.loads(src.read_text(encoding="utf-8"))
    print("회사", len(d.get("cos") or {}), "줄", sum(len(v) for v in (d.get("cos") or {}).values()))


if __name__ == "__main__":
    job = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    OUT.mkdir(parents=True, exist_ok=True)
    for name in job.get("jobs") or []:
        print("=== 작업", name)
        globals()["job_" + name](job)
