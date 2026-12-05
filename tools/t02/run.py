"""HEF-T02 연구 작업 실행기 (research/t02-pit 브랜치 전용, 제품 코드·main 과 무관).

research/t02/job.json {"jobs": [이름, ...]} → 이 파일의 job_<이름>(job) 을 차례로 돈다.
결과는 research/t02/out/ (작은 JSON 만, git 에 올림). 원본 응답은 research/t02/raw/ (git 밖, Actions 아티팩트).

  price_basis   : 네이버 차트가 수정주가인지 비수정인지 — 분할 날짜가 확실한 종목 표본 (10회 이하)
  xbrl_sample   : DART 원본 XBRL 표본 시험 (CEO 승인 2026-12-02, 150회 이하)
                  ① 2012~2014 정기보고서 공시 목록 ② 2014 분기 원본 ③ 정정 전 원본 ④ 2015 분기 원본
                  잰 것: 원본 확보율 · 파싱 가능률 · 정정 전/후 값 차이 · 응답 크기

  delist        : 과거 상장폐지 사건 (CEO 위임 2026-12-03, HEF-T01 LISTING-UNIVERSE)
                  한국: DART 공시검색(list.json) 거래소공시 → 상장폐지·정리매매 공시 메타데이터만
                  미국: SEC EDGAR 분기 색인(form.idx)의 Form 25-NSE·25 → 현재 상장 목록과 대조
  s4_sample     : HEF-T01 S4 재무 판본 표본 (CEO 승인 2026-12-05 PLN-001 조건부 승인 §3, 140회 이하)
                  카드 qhist 접수일(f)이 '원 보고서' 날짜인데 그 기간에 더 늦은 정정 보고서가 있는 76행(53개사)
                  + 정정일이 붙은 대조군 20행. fnlttSinglAcnt 가 지금 어느 접수번호·어떤 값을 주는지 잰다
                  (정정본 값이 원 접수번호로 나오는가 = 원천 식별자 고정 규칙을 정하는 근거). 원문은 받지 않는다
  delist2       : 기간 중 상장 → 지금 비상장 (합병·자진상폐 포함) + 규모(자산총계·public float)·업종
                  KIND 화면은 긁지 않는다 (이용 조건 미확인). 원문 문서는 받지 않는다.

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



# ───────────────────────── delist (HEF-T01 LISTING-UNIVERSE, 생존 편향 크기 측정)
DL_FROM, DL_TO = "20230701", None          # 성적표 장기 주가 시작(2023-09-12)보다 앞에서부터
DL_PAT = re.compile(r"상장폐지|정리매매")


def dart_json(path, **params):
    key = os.environ.get("DART_API_KEY", "")
    if not key:
        raise RuntimeError("DART_API_KEY 없음")
    q = urllib.parse.urlencode(dict(params, crtfc_key=key))
    for i in range(3):
        try:
            d = json.loads(fetch(DART + path + "?" + q, timeout=30))
            return d
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2 * (i + 1))
    raise RuntimeError(str(last)[:100])


def windows(a, b, months=3):
    """[a, b] 를 DART 공시검색 한도(회사 미지정 시 3개월) 안쪽 구간으로 나눈다"""
    d0 = dt.date(int(a[:4]), int(a[4:6]), int(a[6:]))
    end = dt.date(int(b[:4]), int(b[4:6]), int(b[6:]))
    out = []
    while d0 <= end:
        m = d0.month - 1 + months
        nxt = dt.date(d0.year + m // 12, m % 12 + 1, 1)
        d1 = min(end, nxt - dt.timedelta(days=1))
        out.append((d0.strftime("%Y%m%d"), d1.strftime("%Y%m%d")))
        d0 = d1 + dt.timedelta(days=1)
    return out


def dart_market_actions(bgn, end, detail, budget):
    rows, page, calls, names = [], 1, 0, {}
    while calls < budget:
        d = dart_json("list.json", bgn_de=bgn, end_de=end, pblntf_ty="I", pblntf_detail_ty=detail,
                      page_no=page, page_count=100)
        calls += 1
        st = d.get("status")
        if st == "013":
            break
        if st != "000":
            raise RuntimeError("DART list %s %s" % (st, d.get("message", "")[:60]))
        for x in d.get("list") or []:
            nm = re.sub(r"\s+", "", x.get("report_nm") or "")
            names[nm] = names.get(nm, 0) + 1
            if DL_PAT.search(nm):
                rows.append({k: x.get(k) for k in ("corp_code", "corp_name", "stock_code", "corp_cls",
                                                    "report_nm", "rcept_no", "rcept_dt", "flr_nm", "rm")})
        if page >= int(d.get("total_page") or 1):
            break
        page += 1
        time.sleep(0.12)
    return rows, calls, names


def sec_get(url):
    ua = os.environ.get("SEC_USER_AGENT", "")
    if not ua:
        raise RuntimeError("SEC_USER_AGENT 없음")
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(req, timeout=60) as r:
        b = r.read()
        if r.headers.get("Content-Encoding") == "gzip":
            b = gzip.decompress(b)
    time.sleep(0.15)                                  # SEC 공정 이용 한도(초당 10회)보다 훨씬 느리게
    return b


def quarters(a, b):
    y, q = int(a[:4]), (int(a[4:6]) - 1) // 3 + 1
    out = []
    while (y, q) <= (int(b[:4]), (int(b[4:6]) - 1) // 3 + 1):
        out.append((y, q))
        q += 1
        if q == 5:
            y, q = y + 1, 1
    return out


def parse_form_idx(text):
    """EDGAR full-index form.idx (고정폭) → [(form, company, cik, date, path)]"""
    out, body = [], False
    for ln in text.splitlines():
        if ln.startswith("-----"):
            body = True
            continue
        if not body or not ln.strip():
            continue
        m = re.match(r"^(\S+(?: \S+)*?)\s{2,}(.+?)\s{2,}(\d+)\s+(\d{4}-\d{2}-\d{2})\s+(\S+)\s*$", ln)
        if m:
            out.append((m.group(1), m.group(2).strip(), int(m.group(3)), m.group(4), m.group(5)))
    return out


def job_delist(job):
    today = dt.date.today().strftime("%Y%m%d")
    a, b = job.get("delist_from", DL_FROM), job.get("delist_to") or today
    budget = int(job.get("max_dart_calls", 3500))
    calls = 0
    RAW.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "fetch", "--depth=1", "origin", "main"], check=True)
    members = json.loads(subprocess.run(["git", "show", "FETCH_HEAD:config/companies.json"], check=True,
                                        capture_output=True).stdout)
    res = {"updated": now(), "window": [a, b], "source": {}, "kr": {}, "us": {}, "notes": []}

    # ── 한국: DART 거래소공시(I) 중 시장조치(I003) → 이름에 상장폐지·정리매매
    kr_rows, names_all = [], {}
    details = job.get("dart_details") or ["I003", "I001"]
    for det in details:
        for w0, w1 in windows(a, b):
            if calls >= budget:
                res["notes"].append("DART 호출 한도 도달 — %s %s 이후 미수집" % (det, w0))
                break
            r, c, nm = dart_market_actions(w0, w1, det, budget - calls)
            calls += c
            for x in r:
                x["detail"] = det
            kr_rows += r
            for k, v in nm.items():
                names_all[det + ":" + k] = names_all.get(det + ":" + k, 0) + v
            print("DART", det, w0, w1, "호출", c, "상폐 관련", len(r), flush=True)
    seen, uniq = set(), []
    for x in kr_rows:
        if x["rcept_no"] not in seen:
            seen.add(x["rcept_no"])
            uniq.append(x)
    top = sorted(names_all.items(), key=lambda kv: -kv[1])
    res["source"]["dart_list"] = {"calls": calls, "detail_types": details,
                                  "report_names_top": top[:80],
                                  "delist_report_names": sorted({x["report_nm"] for x in uniq})}

    # 회사 단위로 묶고 업종(KSIC)을 붙인다 — 상장사(Y 유가·K 코스닥)만
    by = {}
    for x in uniq:
        if x.get("corp_cls") not in ("Y", "K"):
            continue
        g = by.setdefault(x["corp_code"], {"corp_name": x["corp_name"], "stock_code": x["stock_code"],
                                           "corp_cls": x["corp_cls"], "events": []})
        g["events"].append({"d": x["rcept_dt"], "nm": x["report_nm"], "no": x["rcept_no"], "flr": x["flr_nm"]})
    for g in by.values():
        g["events"].sort(key=lambda e: e["d"])

    # 현재 상장사 전체 업종 (모수) — corpCode.xml 의 종목코드 있는 회사
    zb = fetch(DART + "corpCode.xml?" + urllib.parse.urlencode({"crtfc_key": os.environ["DART_API_KEY"]}), timeout=120)
    calls += 1
    xml = zipfile.ZipFile(io.BytesIO(zb)).read("CORPCODE.xml")
    listed = {}
    for el in ET.fromstring(xml).iter("list"):
        sc = (el.findtext("stock_code") or "").strip()
        if sc:
            listed[(el.findtext("corp_code") or "").strip()] = {"name": (el.findtext("corp_name") or "").strip(), "sc": sc}
    res["source"]["corpcode_listed"] = len(listed)

    need = list(by) + [cc for cc in listed if cc not in by]
    info = {}
    for cc in need:
        if calls >= budget:
            res["notes"].append("DART 호출 한도 도달 — 업종 조회 %d/%d" % (len(info), len(need)))
            break
        try:
            d = dart_json("company.json", corp_code=cc)
        except Exception as e:  # noqa: BLE001
            info[cc] = {"err": str(e)[:60]}
            calls += 1
            continue
        calls += 1
        info[cc] = {"cls": d.get("corp_cls"), "ind": d.get("induty_code") or "", "sc": d.get("stock_code") or ""}
        time.sleep(0.07)
        if len(info) % 500 == 0:
            print("업종 조회", len(info), "/", len(need), flush=True)
    for cc, g in by.items():
        g["induty"] = (info.get(cc) or {}).get("ind", "")
        g["now_listed"] = cc in listed
    kr_members = {v.get("code"): k for k, v in members.items() if v.get("country") == "KR" and v.get("code")}
    sc2cc = {v["sc"]: cc for cc, v in listed.items()}
    mem_ind = {}
    for sc, mid in kr_members.items():
        cc = sc2cc.get(sc)
        mem_ind[mid] = (info.get(cc) or {}).get("ind", "") if cc else None
    listed_ind = {cc: (info.get(cc) or {}).get("ind", "") for cc in listed if cc in info}
    res["kr"] = {"companies": by, "member_induty": mem_ind, "listed_induty": listed_ind,
                 "members_in_delist": sorted(mid for sc, mid in kr_members.items()
                                             if any(g["stock_code"] == sc for g in by.values()))}
    res["source"]["dart_calls_total"] = calls

    # ── 미국: EDGAR 분기 색인의 Form 25-NSE / 25
    if not job.get("no_sec"):
        ev = []
        for y, q in quarters(a, b):
            try:
                t = sec_get("https://www.sec.gov/Archives/edgar/full-index/%d/QTR%d/form.idx" % (y, q)).decode("latin-1")
            except Exception as e:  # noqa: BLE001
                res["notes"].append("EDGAR %dQ%d 실패: %s" % (y, q, str(e)[:60]))
                continue
            rows = [r for r in parse_form_idx(t) if r[0] in ("25-NSE", "25", "25-NSE/A", "25/A")]
            ev += rows
            print("EDGAR %dQ%d 25계열 %d" % (y, q, len(rows)), flush=True)
        tick = json.loads(sec_get("https://www.sec.gov/files/company_tickers.json"))
        live = {int(v["cik_str"]) for v in tick.values()}
        t2c = {v["ticker"].upper(): int(v["cik_str"]) for v in tick.values()}
        nse = {}
        for r in ev:
            if r[0].startswith("25-NSE"):
                nse[r[2]] = nse.get(r[2], 0) + 1
        names_of = {r[2]: r[1] for r in ev}
        exch = {c for c, n in nse.items() if n >= 30                       # 거래소는 분기마다 수십~수백 건
                and re.search(r"EXCHANGE|NASDAQ|NYSE|CBOE|BATS|IEX|ARCA|MARKET", names_of[c].upper())}
        by_us = {}
        for f, name, cik, d, path in ev:
            if cik in exch:
                continue
            g = by_us.setdefault(cik, {"name": name, "events": [], "still_listed": cik in live})
            g["events"].append({"form": f, "d": d, "path": path})
        us_members = {}
        for k, v in members.items():
            if v.get("country") != "US":
                continue
            for p in str(v.get("code") or "").split("·"):
                c = t2c.get(p.strip().upper())
                if c:
                    us_members[k] = c
                    break
        res["us"] = {"issuers": {str(k): v for k, v in by_us.items()}, "exchange_ciks": sorted(exch),
                     "tickers_now": len(live), "members_mapped": len(us_members),
                     "members_with_25": sorted(k for k, c in us_members.items() if c in by_us)}
    save("delist.json", res)
    print(json.dumps({"kr_delist_cos": len(res["kr"].get("companies") or {}), "kr_listed_now": len(listed),
                      "us_issuers_25": len(res["us"].get("issuers") or {}), "dart_calls": calls,
                      "notes": res["notes"]}, ensure_ascii=False))


# ───────────────────────── delist2: 기간 중 상장 → 지금 비상장 (합병·자진상폐 포함) + 규모·업종
def job_delist2(job):
    """한국: 기간 중 거래소공시(I)를 낸 회사 = 그때 상장사. 그중 지금 corp_cls 가 Y·K 가 아닌 곳 = 기간 중 퇴출.
       규모: 퇴출 직전 사업연도 단일회사 주요계정(자산총계·매출액). 회원사 규모도 같은 방식으로 받아 견준다.
       미국: frames API 로 공시된 public float(dei) — 회원사와 퇴출 발행사 규모 비교, 업종은 submissions SIC."""
    today = dt.date.today().strftime("%Y%m%d")
    a, b = job.get("delist_from", DL_FROM), job.get("delist_to") or today
    budget = int(job.get("max_dart_calls", 9000))
    calls = 0
    deadline = time.time() + 60 * float(job.get("minutes", 130))     # 작업 한도(150분) 전에 스스로 멈추고 저장
    subprocess.run(["git", "fetch", "--depth=1", "origin", "main"], check=True)
    members = json.loads(subprocess.run(["git", "show", "FETCH_HEAD:config/companies.json"], check=True,
                                        capture_output=True).stdout)
    prev = json.loads((OUT / "delist.json").read_text(encoding="utf-8"))
    old2 = json.loads((OUT / "delist2.json").read_text(encoding="utf-8")) if (OUT / "delist2.json").exists() else {}
    old_gone = ((old2.get("kr") or {}).get("gone")) or {}
    old_mem = ((old2.get("kr") or {}).get("members")) or {}
    distress_cc = set()
    for cc, g in (prev.get("kr") or {}).get("companies", {}).items():
        for e in g["events"]:
            nm = re.sub(r"\s+", "", e["nm"])
            if ("정리매매개시" in nm) or ("상장폐지결정" in nm and "이전상장" not in nm):
                distress_cc.add(cc)
    res = {"updated": now(), "window": [a, b], "notes": [], "kr": {}, "us": {}}

    # 1) 거래소공시 전체 훑기 → 회사별 첫·마지막 공시일, 공시 이름 전체 빈도 (중간 저장 → 다음 회차가 이어받음)
    ck = OUT / "delist2_ckpt.json"
    cp = json.loads(ck.read_text(encoding="utf-8")) if ck.exists() else {}
    seen, names = cp.get("seen") or {}, cp.get("names") or {}
    distress_cc |= set(cp.get("distress") or [])
    done_w = set(cp.get("done_w") or [])

    def ckpt(**more):
        cp.update(seen=seen, names=names, distress=sorted(distress_cc), done_w=sorted(done_w), **more)
        ck.write_text(json.dumps(cp, ensure_ascii=False), encoding="utf-8")
    for w0, w1 in windows(a, b):
        if w0 in done_w:
            continue
        page = 1
        if time.time() > deadline:
            res["notes"].append("시간 한도 — 공시 훑기 %s 부터 다음 회차" % w0)
            break
        while calls < budget:
            d = dart_json("list.json", bgn_de=w0, end_de=w1, pblntf_ty="I", page_no=page, page_count=100)
            calls += 1
            if d.get("status") == "013":
                break
            if d.get("status") != "000":
                raise RuntimeError("DART list %s" % d.get("status"))
            for x in d.get("list") or []:
                cc, day = x.get("corp_code"), x.get("rcept_dt")
                s0 = seen.setdefault(cc, {"n": x.get("corp_name"), "sc": x.get("stock_code"), "cls": x.get("corp_cls"),
                                          "f": day, "l": day, "k": 0})
                s0["f"], s0["l"], s0["k"] = min(s0["f"], day), max(s0["l"], day), s0["k"] + 1
                nm = re.sub(r"\s+", "", x.get("report_nm") or "")
                names[nm] = names.get(nm, 0) + 1
                if "정리매매개시" in nm or ("상장폐지결정" in nm and "이전상장" not in nm and "가처분" not in nm):
                    distress_cc.add(cc)
                if re.search(r"합병|포괄적주식교환|포괄적교환|공개매수", nm):
                    s0["merge_hint"] = nm[:40]
            if page >= int(d.get("total_page") or 1):
                break
            page += 1
            time.sleep(0.1)
        done_w.add(w0)
        ckpt()
        print("거래소공시", w0, w1, "회사", len(seen), "호출", calls, flush=True)
    res["kr"]["listed_in_window"] = len(seen)
    res["kr"]["report_names"] = sorted(([k, v] for k, v in names.items()
                                        if re.search(r"상장폐지|정리매매|매매거래정지|합병|공개매수|포괄적|자진|이전상장", k)),
                                       key=lambda kv: -kv[1])

    # 2) 지금 회사 구분·업종 (company.json)
    zb = fetch(DART + "corpCode.xml?" + urllib.parse.urlencode({"crtfc_key": os.environ["DART_API_KEY"]}), timeout=120)
    calls += 1
    stock_cc = set()
    for el in ET.fromstring(zipfile.ZipFile(io.BytesIO(zb)).read("CORPCODE.xml")).iter("list"):
        if (el.findtext("stock_code") or "").strip():
            stock_cc.add((el.findtext("corp_code") or "").strip())
    info = cp.get("info") or {}
    order = sorted((c for c in seen if c in stock_cc), key=lambda c: seen[c]["l"])   # 공시가 일찍 끊긴 곳부터
    res["kr"]["with_stock_code"] = len(order)
    t_end = deadline
    for cc in order:
        if cc in info and "err" not in info[cc]:
            continue
        if calls >= budget or time.time() > t_end:
            res["notes"].append("한도(호출·시간) — 회사 구분 %d/%d, 다음 회차에 이어서" % (len(info), len(order)))
            break
        try:
            d = dart_json("company.json", corp_code=cc)
            info[cc] = {"cls": d.get("corp_cls"), "ind": d.get("induty_code") or "", "sc": d.get("stock_code") or ""}
        except Exception as e:  # noqa: BLE001
            info[cc] = {"err": str(e)[:60]}
        calls += 1
        time.sleep(0.05)
        if len(info) % 200 == 0:
            ckpt(info=info)
            print("회사 구분", len(info), "/", len(order), flush=True)
    ckpt(info=info)

    # 3) 퇴출 = 기간 중 거래소공시가 있었고(그때 상장), 종목코드가 있었고(채권만 상장한 회사 제외), 지금 Y·K·N 이 아님
    #    (list.json 의 corp_cls 는 지금 값이라 당시 구분으로 거를 수 없다 — 첫 수집에서 확인)
    gone = {}
    for cc, s0 in seen.items():
        i = info.get(cc) or {}
        if not i or "err" in i or cc not in stock_cc:
            continue
        if i.get("cls") not in ("Y", "K", "N"):
            gone[cc] = dict(s0, now=i.get("cls"), ind=i.get("ind"), why="distress" if cc in distress_cc else "other")
    # 4) 규모: 퇴출 직전 사업연도 자산총계·매출 (단일회사 주요계정). 회원사도 같은 해(2023)로 받는다
    def size_of(cc, year):
        d = dart_json("fnlttSinglAcnt.json", corp_code=cc, bsns_year=str(year), reprt_code="11011")
        if d.get("status") != "000":
            return None
        out = {}
        for x in d.get("list") or []:
            if x.get("fs_div") not in ("CFS", "OFS"):
                continue
            nm = x.get("account_nm")
            v = (x.get("thstrm_amount") or "").replace(",", "")
            if nm in ("자산총계", "매출액") and re.fullmatch(r"-?\d+", v):
                key = "assets" if nm == "자산총계" else "sales"
                if x.get("fs_div") == "CFS" or key not in out:
                    out[key] = int(v)
        return out or None
    for cc, g in sorted(gone.items(), key=lambda kv: kv[1]["l"]):
        if "size" in (old_gone.get(cc) or {}):
            g["size"], g["size_year"] = old_gone[cc]["size"], old_gone[cc].get("size_year")
            continue
        if calls >= budget or time.time() > deadline:
            res["notes"].append("한도(호출·시간) — 퇴출사 규모 일부, 다음 회차에 이어서")
            break
        yr = int(g["l"][:4]) - 1
        try:
            g["size"] = size_of(cc, yr) or size_of(cc, yr - 1)
            g["size_year"] = yr
        except Exception as e:  # noqa: BLE001
            g["size_err"] = str(e)[:50]
        calls += 2 if g.get("size") is None else 1
        time.sleep(0.05)
    sc2cc = {s0["sc"]: cc for cc, s0 in seen.items() if s0.get("sc")}
    msize, skipped_m = {}, 0
    for k, v in members.items():
        if v.get("country") != "KR":
            continue
        if isinstance(old_mem.get(k), dict) and "size" in old_mem[k]:
            msize[k] = old_mem[k]
            continue
        if calls >= budget or time.time() > deadline:
            skipped_m += 1
            continue
        cc = sc2cc.get(str(v.get("code") or ""))
        if not cc:
            msize[k] = None
            continue
        try:
            msize[k] = {"size": size_of(cc, 2023), "ind": (info.get(cc) or {}).get("ind")}
        except Exception as e:  # noqa: BLE001
            msize[k] = {"err": str(e)[:50]}
        calls += 1
        time.sleep(0.05)
    if skipped_m:
        res["notes"].append("한도(호출·시간) — 회원사 규모 %d곳 못 받음, 다음 회차에 이어서" % skipped_m)
    still = {cc: (info.get(cc) or {}).get("ind") for cc, s0 in seen.items()
             if (info.get(cc) or {}).get("cls") in ("Y", "K")}
    res["kr"].update({"gone": gone, "members": msize, "still_listed_induty": still,
                      "distress_from_names": sorted(distress_cc), "dart_calls": calls})

    # 5) 미국: public float (frames) + SIC
    if not job.get("no_sec") and time.time() < deadline + 600:
        floats = {}
        for fr in job.get("frames") or ["CY2023Q2I", "CY2024Q2I", "CY2025Q2I"]:
            try:
                d = json.loads(sec_get("https://data.sec.gov/api/xbrl/frames/dei/EntityPublicFloat/USD/%s.json" % fr))
                for x in d.get("data") or []:
                    floats.setdefault(x["cik"], {})[fr] = x["val"]
            except Exception as e:  # noqa: BLE001
                res["notes"].append("frames %s: %s" % (fr, str(e)[:60]))
        tick = json.loads(sec_get("https://www.sec.gov/files/company_tickers.json"))
        t2c = {v["ticker"].upper(): int(v["cik_str"]) for v in tick.values()}
        mem = {}
        for k, v in members.items():
            if v.get("country") != "US":
                continue
            for p in str(v.get("code") or "").split("·"):
                c = t2c.get(p.strip().upper())
                if c:
                    mem[k] = c
                    break
        prev_us = (prev.get("us") or {}).get("issuers") or {}
        gone_us = {int(c): g for c, g in prev_us.items() if not g.get("still_listed")}
        m_f = {k: max((floats.get(c) or {}).values(), default=None) for k, c in mem.items()}
        vals = sorted(x for x in m_f.values() if x)
        p10 = vals[len(vals) // 10] if vals else None
        big = {c: dict(g, float=max((floats.get(c) or {}).values())) for c, g in gone_us.items()
               if floats.get(c) and p10 and max(floats[c].values()) >= p10}
        sic = {}
        for c in list(big) + list(mem.values()):
            if c in sic:
                continue
            try:
                s1 = json.loads(sec_get("https://data.sec.gov/submissions/CIK%010d.json" % c))
                sic[c] = {"sic": s1.get("sic"), "desc": s1.get("sicDescription"), "name": s1.get("name")}
            except Exception as e:  # noqa: BLE001
                sic[c] = {"err": str(e)[:40]}
        res["us"] = {"member_float": m_f, "member_cik": mem, "p10_float": p10, "big_gone": {str(c): v for c, v in big.items()},
                     "sic": {str(c): v for c, v in sic.items()}, "gone_total": len(gone_us),
                     "gone_with_float": sum(1 for c in gone_us if floats.get(c))}
    save("delist2.json", res)
    print(json.dumps({"kr_listed_in_window": len(seen), "kr_gone": len(gone),
                      "kr_gone_distress": sum(1 for g in gone.values() if g["why"] == "distress"),
                      "us_big_gone": len((res.get("us") or {}).get("big_gone") or {}), "dart_calls": calls,
                      "notes": res["notes"]}, ensure_ascii=False))


# ───────────────────────── delist_why: 퇴출 사유 판정 (회사별 공시 이름) + 미국 대형 퇴출 확인
WHY_DISTRESS = re.compile(r"감사의견|관리종목|실질심사|상장적격성|상장폐지사유발생|회생절차|부도|파산|자본잠식|불성실공시")
WHY_MA = re.compile(r"합병|주식교환|포괄적|공개매수|자진상장폐지|상장폐지신청|지주회사|주식이전|매도청구|공개매수신고")


def job_delist_why(job):
    d2 = json.loads((OUT / "delist2.json").read_text(encoding="utf-8"))
    gone = d2["kr"]["gone"]
    a = d2["window"][0]
    budget = int(job.get("max_dart_calls", 1500))
    calls, why = 0, {}
    deadline = time.time() + 60 * float(job.get("minutes", 120))
    for cc, g in sorted(gone.items(), key=lambda kv: -((kv[1].get("size") or {}).get("assets") or 0)):
        if calls >= budget or time.time() > deadline:
            break
        names, page = [], 1
        while True:
            d = dart_json("list.json", corp_code=cc, bgn_de=str(int(a[:4]) - 1) + a[4:], end_de=g["l"],
                          page_no=page, page_count=100)
            calls += 1
            if d.get("status") != "000":
                break
            names += [re.sub(r"\s+", "", x.get("report_nm") or "") for x in d.get("list") or []]
            if page >= int(d.get("total_page") or 1) or page >= 5:
                break
            page += 1
            time.sleep(0.05)
        dis = sorted({m.group(0) for n in names for m in [WHY_DISTRESS.search(n)] if m})
        ma = sorted({m.group(0) for n in names for m in [WHY_MA.search(n)] if m})
        kind = ("부실" if dis and not ma else "인수합병·자진" if ma and not dis else "혼재" if dis and ma else "판단 불가")
        why[cc] = {"kind": kind, "distress_terms": dis, "ma_terms": ma, "n_reports": len(names)}
    out = {"updated": now(), "kr_why": why, "notes": [] if len(why) == len(gone) else ["사유 판정 %d/%d" % (len(why), len(gone))]}
    # 미국: 대형 퇴출 발행사의 지금 티커·거래소·이전 사명·frames 값 일관성
    if not job.get("no_sec"):
        us = d2.get("us") or {}
        chk = {}
        for c, g in (us.get("big_gone") or {}).items():
            try:
                s1 = json.loads(sec_get("https://data.sec.gov/submissions/CIK%010d.json" % int(c)))
            except Exception as e:  # noqa: BLE001
                chk[c] = {"err": str(e)[:50]}
                continue
            rec = s1.get("filings", {}).get("recent", {})
            forms = list(zip(rec.get("form", [])[:400], rec.get("filingDate", [])[:400]))
            chk[c] = {"name": s1.get("name"), "tickers": s1.get("tickers"), "exchanges": s1.get("exchanges"),
                      "former": [f.get("name") for f in s1.get("formerNames") or []][:5],
                      "last_10k": next((d for f, d in forms if f in ("10-K", "20-F", "40-F")), None),
                      "form15": next((d for f, d in forms if f.startswith("15")), None),
                      "events25": g.get("events")}
        fl = {}
        for fr in job.get("frames") or ["CY2023Q2I", "CY2024Q2I", "CY2025Q2I"]:
            try:
                dd = json.loads(sec_get("https://data.sec.gov/api/xbrl/frames/dei/EntityPublicFloat/USD/%s.json" % fr))
                for x in dd.get("data") or []:
                    if str(x["cik"]) in chk:
                        fl.setdefault(str(x["cik"]), {})[fr] = x["val"]
            except Exception as e:  # noqa: BLE001
                out["notes"].append("frames %s: %s" % (fr, str(e)[:50]))
        for c, v in fl.items():
            chk[c]["floats"] = v
        out["us_check"] = chk
    out["dart_calls"] = calls
    save("delist_why.json", out)
    print(json.dumps({"kr_why": len(why), "kinds": {k: sum(1 for v in why.values() if v["kind"] == k)
                                                    for k in ("부실", "인수합병·자진", "혼재", "판단 불가")},
                      "us_checked": len(out.get("us_check") or {}), "calls": calls}, ensure_ascii=False))


# ───────────────────────── delist_band: 같은 규모대 생존 상장사 (퇴출률의 분모)
def job_delist_band(job):
    """지금 상장(Y·K) 중 회원사가 아닌 회사의 2023 사업연도 자산총계 — 규모대별 퇴출률 분모"""
    d2 = json.loads((OUT / "delist2.json").read_text(encoding="utf-8"))
    ck = json.loads((OUT / "delist2_ckpt.json").read_text(encoding="utf-8"))
    seen, info = ck["seen"], ck["info"]
    subprocess.run(["git", "fetch", "--depth=1", "origin", "main"], check=True)
    members = json.loads(subprocess.run(["git", "show", "FETCH_HEAD:config/companies.json"], check=True,
                                        capture_output=True).stdout)
    mcodes = {str(v.get("code")) for v in members.values() if v.get("country") == "KR"}
    prev = json.loads((OUT / "delist_band.json").read_text(encoding="utf-8")) if (OUT / "delist_band.json").exists() else {}
    band = prev.get("still") or {}
    budget, calls = int(job.get("max_dart_calls", 3000)), 0
    deadline = time.time() + 60 * float(job.get("minutes", 120))
    todo = [cc for cc, i in info.items() if (i or {}).get("cls") in ("Y", "K")
            and (seen.get(cc) or {}).get("sc") not in mcodes and cc not in band]
    for cc in todo:
        if calls >= budget or time.time() > deadline:
            break
        try:
            d = dart_json("fnlttSinglAcnt.json", corp_code=cc, bsns_year="2023", reprt_code="11011")
            calls += 1
            a = None
            if d.get("status") == "000":
                for x in d.get("list") or []:
                    v = (x.get("thstrm_amount") or "").replace(",", "")
                    if x.get("account_nm") == "자산총계" and re.fullmatch(r"-?\d+", v):
                        if x.get("fs_div") == "CFS" or a is None:
                            a = int(v)
            band[cc] = {"assets": a, "ind": info[cc].get("ind")}
        except Exception as e:  # noqa: BLE001
            band[cc] = {"err": str(e)[:40]}
        time.sleep(0.05)
        if len(band) % 300 == 0:
            save("delist_band.json", {"updated": now(), "still": band})
            print("규모대 분모", len(band), "/", len(todo) + len(prev.get("still") or {}), flush=True)
    left = len([cc for cc in todo if cc not in band])
    save("delist_band.json", {"updated": now(), "still": band, "left": left, "dart_calls": calls})
    print(json.dumps({"still_sized": sum(1 for v in band.values() if v.get("assets")), "left": left, "calls": calls},
                     ensure_ascii=False))


# ───────────────────────── us_band: 미국 같은 규모대 발행사 수 (분모)
def float_of(vals):
    """frames public float 여러 해 → 대표값. 해마다 10배 넘게 튀면(단위 오류 의심) 가장 작은 값"""
    v = sorted(x for x in vals if x and x > 0)
    if not v:
        return None
    return v[0] if v[-1] / v[0] > 10 else v[len(v) // 2]


def job_us_band(job):
    d2 = json.loads((OUT / "delist2.json").read_text(encoding="utf-8"))
    p10 = d2["us"]["p10_float"]
    fl = {}
    for fr in job.get("frames") or ["CY2023Q2I", "CY2024Q2I", "CY2025Q2I"]:
        dd = json.loads(sec_get("https://data.sec.gov/api/xbrl/frames/dei/EntityPublicFloat/USD/%s.json" % fr))
        for x in dd.get("data") or []:
            fl.setdefault(x["cik"], []).append(x["val"])
    big = {c: float_of(v) for c, v in fl.items()}
    big = {c: f for c, f in big.items() if f and f >= p10}
    known = d2["us"].get("sic") or {}
    sic, calls = {}, 0
    deadline = time.time() + 60 * float(job.get("minutes", 60))
    for c in big:
        if str(c) in known and known[str(c)].get("sic"):
            sic[str(c)] = known[str(c)]["sic"]
            continue
        if time.time() > deadline:
            break
        try:
            s1 = json.loads(sec_get("https://data.sec.gov/submissions/CIK%010d.json" % c))
            sic[str(c)] = s1.get("sic")
            calls += 1
        except Exception:  # noqa: BLE001
            pass
    save("us_band.json", {"updated": now(), "p10": p10, "n_filers_float": len(fl), "big": {str(c): f for c, f in big.items()},
                          "sic": sic, "sec_calls": calls, "left": len(big) - len(sic)})
    print(json.dumps({"filers": len(fl), "big": len(big), "sic": len(sic), "calls": calls}, ensure_ascii=False))

S4_ACC = {"rev": ("매출액", "수익(매출액)", "영업수익", "매출"), "op": ("영업이익",), "ni": ("당기순이익", "분기순이익", "반기순이익")}


def job_s4_sample(job):
    """행마다 fnlttSinglAcnt(회사, 연도, 보고서) 1회 → 응답 접수번호가 원 보고서·정정 보고서 중 무엇인가, 주요 계정 누적값.
    카드 qhist 값(분기 단독, 억 원)과의 대조는 결과 JSON 을 받은 뒤 제품 브랜치에서 한다 (여기서는 원천 값만 남김)"""
    key = os.environ.get("DART_API_KEY")
    if not key:
        print("DART_API_KEY 없음 — 건너뜀")
        return
    d = Dart(key, int(job.get("max_calls", 140)))
    out, tally = [], {}
    for r in job.get("rows") or []:
        rec = {k: r[k] for k in ("id", "p", "bsns_year", "reprt_code", "original", "corrections", "group")}
        try:
            body = json.loads(d.raw("fnlttSinglAcnt.json", corp_code=r["corp_code"], bsns_year=r["bsns_year"],
                                    reprt_code=r["reprt_code"]).decode("utf-8"))
        except RuntimeError as e:
            rec["error"] = str(e)[:80]
            out.append(rec)
            if "상한" in str(e):
                break
            continue
        rec["status"] = body.get("status")
        lst = body.get("list") or []
        rcs = sorted({x.get("rcept_no") for x in lst if x.get("rcept_no")})
        rec["api_rcept"] = rcs
        days = sorted({x[:8] for x in rcs})
        kind = ("none" if not days else "correction" if days and days[-1] in r["corrections"] and days[-1] != r["original"]
                else "original" if days == [r["original"]] else "other")
        rec["api_is"] = kind
        tally[(r["group"], kind)] = tally.get((r["group"], kind), 0) + 1
        vals = {}
        for fs in ("CFS", "OFS"):
            for x in lst:
                if x.get("fs_div") != fs:
                    continue
                nm = re.sub(r"\s", "", x.get("account_nm") or "")
                for f, names in S4_ACC.items():
                    if f not in vals.get(fs, {}) and any(nm.startswith(n) for n in names):
                        raw = (x.get("thstrm_add_amount") or x.get("thstrm_amount") or "").strip()
                        v = re.sub(r"[^0-9]", "", raw)
                        neg = raw.startswith("(") or raw.startswith("-")
                        vals.setdefault(fs, {})[f] = (-int(v) if neg else int(v)) if v else None
        rec["values"] = vals
        out.append(rec)
    save("s4_sample.json", {"updated": now(), "calls": d.calls, "cap": d.cap, "rows": out,
                            "tally": {"%s|%s" % k: v for k, v in sorted(tally.items())}})
    print(json.dumps({"calls": d.calls, "tally": {"%s|%s" % k: v for k, v in sorted(tally.items())}}, ensure_ascii=False))


if __name__ == "__main__":
    job = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    OUT.mkdir(parents=True, exist_ok=True)
    for name in job.get("jobs") or []:
        print("=== 작업", name)
        globals()["job_" + name](job)
