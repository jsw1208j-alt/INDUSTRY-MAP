"""종목코드 검사: 지도의 회사 코드가 실제로 그 회사인지 DART·SEC(야후는 AUDIT_YAHOO=1 일 때만)에서 확인한다.

python tools/audit_codes.py [후보.json]  →  audit/result.json
후보.json: {"id": ["이름", "코드", "국가", "영문명"], ...}  (지도에 아직 없는 회사도 같이 검사)
"""
import json, os, sys, time, urllib.parse, urllib.request, zipfile, io, re
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import build_cards as bc

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
SUF = {"JP": ".T", "HK": ".HK", "TW": ".TW", "DE": ".DE", "FR": ".PA", "NL": ".AS", "GB": ".L", "CH": ".SW",
       "DK": ".CO", "SE": ".ST", "IT": ".MI", "FI": ".HE", "AU": ".AX", "CA": ".TO", "BE": ".BR", "SA": ".SR",
       "CZ": ".PR", "ES": ".MC", "NO": ".OL", "IN": ".NS", "SG": ".SI", "IL": ".TA", "BR": ".SA", "CL": ".SN",
       "KZ": ".IL", "AT": ".VI", "PL": ".WA", "IE": ".IR", "TH": ".BK", "ID": ".JK", "MY": ".KL", "VN": ".VN",
       "MX": ".MX", "LU": ".AS", "AR": ".BA", "ZA": ".JO"}


def get(url, ua=UA, tries=2, timeout=25):
    last = None
    for _ in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:
            last = e
            time.sleep(1.5)
    raise RuntimeError(str(last))


def yahoo(sym):
    try:
        d = json.loads(get("https://query1.finance.yahoo.com/v8/finance/chart/%s?range=5d&interval=1d" % urllib.parse.quote(sym), tries=1, timeout=8))
        r = (d.get("chart", {}).get("result") or [None])[0]
        if not r:
            return None
        m = r.get("meta", {})
        return {k: m.get(k) for k in ("symbol", "longName", "shortName", "exchangeName", "fullExchangeName", "currency", "instrumentType", "regularMarketPrice")}
    except Exception as e:
        return {"error": str(e)[:120]}


def ysyms(code, cc):
    code = code.split("·")
    out = []
    home = code[0].strip()
    if cc == "KR":
        return [home + ".KS", home + ".KQ"]
    if cc == "CN" and re.fullmatch(r"\d{6}", home):
        out.append(home + (".SS" if home.startswith(("6", "9")) else ".SZ"))
    elif cc == "HK" or (cc == "CN" and re.fullmatch(r"\d{4,5}", home)):
        out.append(home.lstrip("0").zfill(4) + ".HK")
    elif cc == "GB" and home.endswith("."):
        out.append(home[:-1] + ".L")
    elif cc in SUF and cc != "US":
        out.append(home + SUF[cc])
    if re.fullmatch(r"[A-Z][A-Z.\-]{0,6}", home):
        out.append(home)
    for extra in code[1:]:
        e = extra.strip()
        if re.fullmatch(r"[A-Z][A-Z.\-]{0,6}", e):
            out.append(e)
    seen = []
    for s in out:
        if s not in seen:
            seen.append(s)
    return seen


def main():
    m = bc.read_map()
    rows = {k: [v[0], str(v[1]), v[2], ""] for k, v in m["C"].items() if v[1] != "—"}
    prof = bc._grab(open(bc.ROOT / "map.html", encoding="utf-8").read(), "PROF") or {}
    for k in rows:
        rows[k][3] = (prof.get(k) or [""])[0]
    if len(sys.argv) > 1:
        for k, v in json.load(open(sys.argv[1], encoding="utf-8")).items():
            rows[k] = list(v) + [""] * (4 - len(v))
    res = {"rows": rows, "dart": {}, "sec": {}, "yahoo": {}, "errors": []}
    key = os.environ.get("DART_API_KEY", "").strip()
    if key:
        d = bc.Dart(key)
        try:
            body = d.raw("corpCode.xml")
            with zipfile.ZipFile(io.BytesIO(body)) as z:
                xml = z.read(z.namelist()[0]).decode("utf-8")
            listed = {}
            for blk in re.findall(r"<list>(.*?)</list>", xml, re.S):
                g = lambda t: (re.search("<%s>(.*?)</%s>" % (t, t), blk, re.S) or [None, ""])[1].strip()
                if g("stock_code"):
                    listed[g("stock_code")] = (g("corp_code"), g("corp_name"))
            res["dart_listed_count"] = len(listed)
            res["dart_all"] = {sc: v[1] for sc, v in listed.items()}
            for k, (name, code, cc, eng) in rows.items():
                if cc != "KR":
                    continue
                sc = code.split("·")[0].strip()
                if not re.fullmatch(bc.KR_CODE, sc):
                    continue
                if sc not in listed:
                    res["dart"][k] = {"missing": True}
                    continue
                cid, cn = listed[sc]
                info = {"corp_name": cn}
                try:
                    c = d.get("company.json", corp_code=cid)
                    info.update({x: c.get(x) for x in ("corp_name_eng", "stock_name", "corp_cls", "ceo_nm", "est_dt", "adres", "induty_code", "hm_url", "acc_mt")})
                except Exception as e:
                    info["error"] = str(e)[:120]
                res["dart"][k] = info
        except Exception as e:
            res["errors"].append("DART: %s" % e)
    ua = os.environ.get("SEC_USER_AGENT", "").strip() or "industry-map audit admin@example.com"
    try:
        s = json.loads(get("https://www.sec.gov/files/company_tickers_exchange.json", ua=ua))
        idx = {r[2].upper(): {"cik": r[0], "name": r[1], "exchange": r[3]} for r in s["data"]}
        for k, (name, code, cc, eng) in rows.items():
            if cc == "KR":
                continue
            for t in [x.strip() for x in code.split("·")]:
                if t.upper() in idx:
                    res["sec"].setdefault(k, {})[t] = idx[t.upper()]
    except Exception as e:
        res["errors"].append("SEC: %s" % e)
    os.makedirs("audit", exist_ok=True)
    json.dump(res, open("audit/result.json", "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    print("dart/sec saved", len(res["dart"]), len(res["sec"]), res["errors"], flush=True)
    from concurrent.futures import ThreadPoolExecutor

    def one(item):
        k, (name, code, cc, eng) = item
        if code.startswith("비상장") or not re.search(r"\d{4}|[A-Z]{1,6}", code):
            return k, None
        out = {}
        for sym in ysyms(code, cc):
            out[sym] = yahoo(sym)
            if cc == "KR" and out[sym] and out[sym].get("shortName"):
                break
        return k, out
    t0 = time.time()
    if os.environ.get("AUDIT_YAHOO") != "1":
        print("yahoo skipped"); return
    with ThreadPoolExecutor(6) as ex:
        for k, out in ex.map(one, list(rows.items())):
            if out is not None:
                res["yahoo"][k] = out
    print("yahoo done %.0fs" % (time.time() - t0), flush=True)
    os.makedirs("audit", exist_ok=True)
    json.dump(res, open("audit/result.json", "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    print("done", len(rows), "rows; dart", len(res["dart"]), "sec", len(res["sec"]), "errors", res["errors"])


if __name__ == "__main__":
    main()
