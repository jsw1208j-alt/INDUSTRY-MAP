"""외부 지적 검증: 법인 상장 시장 원장의 시장 구분 반전과 2023-12-31 비상장 판정 법인의 원인 분류 → JSON.
usage: python3 -I entity_ledger_reversal.py LEDGER ENTITY_LISTING_DIFF STORE OUT_JSON
LEDGER 는 화이트리스트 태그(DomesticExchange·EntityCentralIndexKey)만 담은 원장이다. STORE 는 KRX 상장 시작일 확인(사후 QC)에만 읽기 전용으로 연다.
"""
import collections, csv, datetime as dt, json, sys
import duckdb

LED, DIFF, STORE, OUT = sys.argv[1:5]
LIST, NON = {"KOSPI", "KOSDAQ"}, {"OTHER", "KONEX"}
rows = list(csv.DictReader(open(LED, encoding="utf-8")))
acc = [r for r in rows if not r["reject_reason"]]
by = collections.defaultdict(list)
for r in acc:
    by[r["corp_code"]].append(r)
corps = sorted({r["corp_code"] for r in rows})


def reversal_by_filing(c):
    st = 0
    for r in sorted(by[c], key=lambda r: (r["known_at"], r["rcept_no"])):
        m = r["market_class"]
        if st == 0 and m in LIST: st = 1
        elif st == 1 and m in NON: st = 2
        elif st == 2 and m in LIST: return True
    return False


def reversal_by_day(c):  # 같은 날 여러 구분이 섞인 날은 건너뛴다
    d = collections.defaultdict(set)
    for r in by[c]:
        d[r["known_at"]].add(r["market_class"])
    st = 0
    for k in sorted(d):
        if len(d[k]) > 1:
            continue
        m = next(iter(d[k]))
        if st == 0 and m in LIST: st = 1
        elif st == 1 and m in NON: st = 2
        elif st == 2 and m in LIST: return True
    return False


sd = collections.defaultdict(set)
for r in acc:
    sd[(r["corp_code"], r["known_at"])].add(r["market_class"])
conf = sorted(k for k, v in sd.items() if len(v) > 1)
out = {"denominator_corps": len(corps), "accepted_rows": len(acc),
       "reversal_corps_by_day_excl_mixed_days": sum(map(reversal_by_day, corps)),
       "reversal_corps_by_filing": sum(map(reversal_by_filing, corps)),
       "same_day_mixed_corp_days": len(conf),
       "same_day_mixed_only_listed_classes": [list(k) for k in conf if sd[k] <= LIST]}
yr = collections.defaultdict(collections.Counter)
for r in acc:
    yr[f'{r["known_at"][:4]}|{r["report_kind"]}'][r["market_class"]] += 1
out["by_year_report_kind"] = {k: {"rows": sum(v.values()), "other_or_konex": v["OTHER"] + v["KONEX"]} for k, v in sorted(yr.items())}

t = "2023-12-31"
diff = [r for r in csv.DictReader(open(DIFF, encoding="utf-8")) if r["asof"] == t]
nl = [r for r in diff if r["entity_market_class"] in ("OTHER", "KONEX", "CONFLICT")]
con = duckdb.connect(STORE, read_only=True)
krx_start = dict(con.execute("SELECT e.corp_code_561, min(k.start_date) FROM entity e JOIN krx_listing k ON k.stock_code = e.stock_code "
                             "WHERE e.corp_code_561 IS NOT NULL GROUP BY 1").fetchall())
cls = []
for r in nl:
    c = r["corp_code"]
    obs = [o for o in by[c] if o["known_at"] < t]
    prior_listed = any(o["market_class"] in LIST for o in obs)
    k = max(o["known_at"] for o in obs)
    last = [o for o in obs if o["known_at"] == k]
    prev_max = max([o["observed_period_end"] for o in obs if o["known_at"] < k] or [""])
    older = all(o["observed_period_end"] < prev_max for o in last)
    krx = r["qc_krx_listed_by_current_code"] == "True"
    if not krx:
        kind = "NOT_LISTED_AT_T_PER_KRX"
    elif not prior_listed:
        kind = "NEW_LISTING_LAG"
    else:
        kind = "LISTED_HISTORY_THEN_NON_LISTED_ENTRY"
    cls.append({"corp_code": c, "class_at_t": r["entity_market_class"], "krx_listed_at_t_qc": krx, "krx_first_start": krx_start.get(c),
                "prior_listed_observation": prior_listed, "last_day": k, "last_report_kind": sorted({o["report_kind"] for o in last}),
                "last_is_older_period_refiling": older, "kind": kind})
out["asof_2023_12_31"] = {"non_listed_or_conflict": len(nl), "by_class": dict(collections.Counter(x["class_at_t"] for x in cls)),
                          "by_kind": dict(collections.Counter(x["kind"] for x in cls)),
                          "last_obs_older_period_refiling": sum(x["last_is_older_period_refiling"] for x in cls),
                          "last_obs_half_year_report": sum(x["last_report_kind"] == ["반기보고서"] for x in cls),
                          "corps": cls}


# 대안 규칙 영향(채택 안 함, 기록만): 같은 날 KOSPI·KOSDAQ 섞임은 상장, 최근 '보고 기간' 관찰 우선
def asof_class(c, tt, mode):
    td = dt.date.fromisoformat(tt)
    obs = [r for r in by[c] if r["known_at"] < tt and (td - dt.date.fromisoformat(r["known_at"])).days <= 400]
    if not obs:
        return "NO_OBS"
    key = (lambda r: r["known_at"]) if mode == "latest_day" else (lambda r: (r["observed_period_end"], r["known_at"]))
    k = max(map(key, obs))
    s = {r["market_class"] for r in obs if key(r) == k}
    return "LISTED" if s <= LIST else ("CONFLICT" if len(s) > 1 else next(iter(s)))


alt = {}
allrows = list(csv.DictReader(open(DIFF, encoding="utf-8")))
for tt in ("2017-12-31", "2020-12-31", "2023-12-31"):
    rs = [r for r in allrows if r["asof"] == tt and r["security_link_status"] == "NO_LINK_EVIDENCE_AT_ASOF"]
    for mode in ("latest_day", "latest_period"):
        v = {r["corp_code"]: asof_class(r["corp_code"], tt, mode) for r in rs}
        krx = {r["corp_code"]: r["qc_krx_listed_by_current_code"] == "True" for r in rs}
        alt[f"{tt}|{mode}"] = {"listed": sum(x == "LISTED" for x in v.values()),
                               "listed_but_krx_not": sum(v[c] == "LISTED" and not krx[c] for c in v),
                               "krx_listed_but_not": sum(v[c] != "LISTED" and krx[c] for c in v)}
out["alternative_rule_effect_not_adopted"] = alt
json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(json.dumps({k: v for k, v in out.items() if k not in ("by_year_report_kind", "asof_2023_12_31", "alternative_rule_effect_not_adopted")}, ensure_ascii=False))
print(json.dumps({k: v for k, v in out["asof_2023_12_31"].items() if k != "corps"}, ensure_ascii=False))
print(json.dumps(alt))
