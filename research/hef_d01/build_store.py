"""HANDARI Financial Version Store — 독립 시제품 v0.2 (HEF-D01 Gate 5-A 보완).

v0.2 변경 (감사 G4-A01~A03)
- 통화·단위: fshist 기간별 통화(cur)를 그대로 저장. 통화 미확인 값은 pit_eligible=false·CURRENCY_UNCONFIRMED 로 격리.
  XBRL 원본 복원값은 통화 필드가 없다. 같은 기업·기간 fshist 통화를 상속하지 않는다(전면 금지) — 통화는 NULL, pit_eligible=false,
  use_restriction=CURRENCY_NOT_IN_SOURCE. 같은 기간 통화는 currency_hint 에 감사용으로만 남긴다. pit_eligible 값은 currency_basis='fshist.cur'(API 응답의 통화 필드)뿐이다.
- 법인 키(corp_key): api_latest·xbrl_original = 기존 561 corp_code. bulk_latest = 식별 등급 VERIFIED_CURRENT_LINK 인
  종목코드의 corp_code, 그 외는 'UNRESOLVED:<종목코드>' → 종목코드만으로 서로 다른 법인의 판이 합쳐지지 않는다.
  기존 561 corp_code 와 고유번호 연결표 corp_code 가 다르면 entity.corp_code_conflict=true.
- 원본 판정: versioning.grade_version — 값을 낸 공시의 접수일까지 나온 공시만 보는 시점 판정 (CLOSEOUT-002 의무 2).
  전체 이력 판정은 grade_expost·grade_reason_expost 에 감사용으로만 남기고 q_version_expost(사후 QC)로만 쓴다.
- 지주사 매출 (CLOSEOUT-002 의무 1): 전체 기간 지주사 목록으로 매출을 일괄 비적격 처리하지 않는다. 두 가지를 나눈다.
  · 매출 정의 불확실성 — 기간 속성. 지주사 근거가 처음 나온 기간(holding_from_period) 이후 기간의 매출만 해당.
  · 시점별 분류 — 그 근거가 실제로 공시된 날(holding_known_from = 근거 기간 정기보고서의 최초 접수일, filing 표) 이후에만 알려진 것으로 본다.
  PIT 조회는 둘 다 만족(근거 기간 이후 매출 AND 근거 공시가 t 이전)할 때만 뺀다. 사후 QC 조회는 공시 시점과 무관하게 근거 기간 이후 매출을 뺀다.
- 조회 키: (corp_key, period_end, scope, item_std, value_kind, currency, unit).

사용: python build_store.py STORE_PATH L2_DIR M1_DIR G3_DIR G4_DIR HEF_T01_FIN_VERSIONS_JSON HOLDING_FIRMS_CSV GUARDS_DIR [KRX_DIR|-] [SECURITY_LINK_LEDGER_CSV]
SECURITY_LINK_LEDGER_CSV(선택, DB-024): security_links.py 형식의 법인-증권 연결 근거 원장(추가 전용). 없으면 company_info.json 의
  현재 스냅샷 관찰(seen_at)만 근거로 쓴다 — 관찰 날짜 이전으로 소급하지 않는다. KRX 없이 원장만 줄 때는 KRX 자리에 '-'.
KRX_DIR(선택): krx_evidence.py 산출물 (krx_listing_intervals.csv, krx_identity_classes.csv). 있으면 listed_asof(t)·strict_listed_value_asof(t) 를 만든다 (G5-AUDIT A08).
"""
import csv
import gzip
import hashlib
import json
import os
import re
import sys

import duckdb
import polars as pl

from filing_evidence import LEGAL_OBSERVATIONS
import identity_rules
import pit_flags
import security_links
import entity_listing_evidence as elx
from versioning import REPORT_CODE, KNOWN_TAGS, date_supported, classify_title, currency_unit, grade_version, grade_version_expost

STORE_VERSION = "hfvs-proto-0.7.0-db024"
Q = {"11013": (1, "03"), "11012": (2, "06"), "11014": (3, "09"), "11011": (4, "12")}
LAST_DAY = {"03": "31", "06": "30", "09": "30", "12": "31"}
KEY = "corp_key, period_end, scope, item_std, value_kind, currency, unit"
# 시점 조회. 같은 날 정정이 여럿이면 접수번호가 가장 큰 판(최종본)의 값만 쓴다. (접수번호 앞 8자리가 접수일이라 번호 순서가 곧 시간 순서)
# 더 늦은 값 포함 공시(날짜가 늦거나, 같은 날이라도 접수번호가 더 큼)가 t 이전에 나왔는데 그 판의 값이 없으면 이전 판을 내주지 않는다 (G5-AUDIT A05).
VALUE_ASOF_SQL = f"""CREATE MACRO value_asof(t) AS TABLE
  WITH e AS (SELECT * FROM fact_version WHERE pit_eligible AND available_at IS NOT NULL AND available_at < t),
       m AS (SELECT {KEY}, max(available_at) AS a FROM e GROUP BY ALL),
       top AS (SELECT {KEY}, m.a, max(e.rcept_no) AS top_rcept
               FROM e JOIN m USING ({KEY}) WHERE e.available_at = m.a GROUP BY ALL),
       lf AS (SELECT corp_code AS corp_key, period_end, filed_date AS latest_filed, rcept_no AS latest_rcept
              FROM filing WHERE value_bearing AND publication_verified AND period_end IS NOT NULL AND filed_date < t
              QUALIFY row_number() OVER (PARTITION BY corp_code, period_end ORDER BY filed_date DESC, rcept_no DESC) = 1),
       r AS (
         SELECT e.corp_key, e.period_end, e.scope, e.item_std, e.value_kind, e.currency, e.unit, top.a AS available_at,
                top.top_rcept,
                CASE WHEN count(DISTINCT e.value)=1 THEN min(e.value) END AS value,
                CASE WHEN count(DISTINCT e.value)=1 THEN 'OK' ELSE 'CONFLICT' END AS status,
                list(DISTINCT e.grade) AS grades, list(DISTINCT e.rcept_no) AS rcepts, list(DISTINCT e.source) AS sources
         FROM e JOIN top USING ({KEY})
         WHERE e.available_at = top.a AND e.rcept_no = top.top_rcept GROUP BY ALL)
  SELECT r.corp_key, r.period_end, r.scope, r.item_std, r.value_kind, r.currency, r.unit, r.available_at,
         CASE WHEN (lf.latest_filed, lf.latest_rcept) > (r.available_at, r.top_rcept) THEN NULL ELSE r.value END AS value,
         CASE WHEN (lf.latest_filed, lf.latest_rcept) > (r.available_at, r.top_rcept)
              THEN 'BLOCKED_AMENDMENT_NOT_RESTORED' ELSE r.status END AS status,
         r.grades, r.rcepts, r.sources, lf.latest_filed
  FROM r LEFT JOIN lf ON lf.corp_key = r.corp_key AND lf.period_end = r.period_end"""

FV_SCHEMA = {k: pl.String for k in [
    "source", "corp_key", "corp_code", "stock_code", "period_end", "scope", "statement_raw", "item_code", "item_std",
    "value_kind", "currency", "unit", "currency_basis", "rcept_no", "original_rcept_no", "amend_tags", "published_at",
    "available_at", "grade", "grade_reason", "use_restriction", "source_ref", "ingested_at", "transform_version",
    "grade_expost", "grade_reason_expost", "period_length_basis"]}
FV_SCHEMA["currency_hint"] = pl.String
FV_SCHEMA.update({"fiscal_year": pl.Int32, "fiscal_q": pl.Int8, "value": pl.Int64, "pit_eligible": pl.Boolean})


# 통화 근거 검사 (CLOSEOUT-002 의무 4). '<>' 는 currency_basis 가 NULL 이면 NULL(=거짓)이 되어 위반을 놓친다 → IS DISTINCT FROM.
CURRENCY_GUARD_SQL = ("SELECT count(*) FROM fact_version WHERE pit_eligible "
                      "AND (currency IS NULL OR currency_basis IS DISTINCT FROM 'fshist.cur')")

# P0-01: 지주사 원천 공시 근거 문구 의미 검증 토큰 (긍정 근거 + 부정 문맥 거부)
HOLDING_POSITIVE_TOKENS = ("지주회사", "지주사업", "지주부문", "배당금수익", "상표권사용수익", "상표권", "지분법", "holding company")
HOLDING_NEGATION_TOKENS = ("지주회사가 아니", "지주회사에 해당하지", "지주회사가 아님", "비지주", "not a holding company", "지주회사 해당 없음")


def _decode_primary_text(raw_bytes):
    for enc in ("utf-8", "cp949", "euc-kr"):
        try:
            text = raw_bytes.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        text = raw_bytes.decode("utf-8", errors="ignore")
    stripped = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", stripped).strip()


def holding_statement_supported(doc_text, quote):
    """Conservative issuer-specific completed-status statement check.
    This is a screening check, not proof of legal classification or source authenticity.
    Ambiguous sentences must be reviewed, never promoted by keywords alone.
    """
    if not quote or not any(tok in quote.lower() for tok in HOLDING_POSITIVE_TOKENS):
        return False
    for match in re.finditer(re.escape(quote), doc_text):
        left = max(doc_text.rfind(".", 0, match.start()), doc_text.rfind("!", 0, match.start()),
                   doc_text.rfind("?", 0, match.start()))
        ends = [doc_text.find(ch, match.end()) for ch in (".", "!", "?")]
        right = min((x for x in ends if x >= 0), default=len(doc_text))
        sentence = doc_text[left + 1:right].strip().lower()
        if len(sentence) > 300:
            continue
        if any(tok in sentence for tok in HOLDING_NEGATION_TOKENS):
            continue
        if re.search(r"최대주주|모회사|자회사|계열회사|타사|제3자|검토|예정|계획|추진|가능성|가정|목표|아니|않[았는]|해당하지|전환\s*전", sentence):
            continue
        if re.search(r"(?:당사|당해\s*회사|우리\s*회사)(?:는|가|은)\s*.{0,100}?"
                     r"지주회사(?:로\s*전환\s*(?:함|하였|했|완료)|"
                     r"(?:입니다|이다|임|에\s*해당(?:함|합니다|한다))|"
                     r"\s*전환.{0,60}?(?:완료하였|완료했|완료함))", sentence):
            return True
    return False


def verify_holding_primary_evidence(row, hold_dir, filing_index):
    """P0-01: 원천 공시 파일 바이트 해시·원문 문구 실재·의미·공시 메타 일치를 모두 검증한다.
    Returns (holding_known_from, holding_known_basis, verification_status).
    """
    period = row.get("holding_from_period")
    if not period:
        return None, None, None
    rcept = (row.get("holding_evidence_rcept_no") or "").strip()
    src_rel = (row.get("holding_evidence_source_path") or "").strip()
    if not rcept and not src_rel:
        return None, "UNVERSIONED_BULK_UNCONFIRMED", "UNVERSIONED_BULK"
    if not rcept:
        return None, "UNVERIFIED_EVIDENCE_RECEIPT", "MISSING_RCEPT_NO"

    # DB-024: 근거 공시는 접수번호로만 찾는다. 현재 종목코드로 찾으면 미래의 코드 변경·재사용이 과거 근거 검증을 바꾼다.
    # 같은 접수번호가 서로 다른 법인·기간으로 두 번 나오면 모호(None)로 보고 검증하지 않는다.
    expected_corp = (row.get("holding_evidence_corp_code") or row.get("corp_code_561") or row.get("corp_code") or "").strip()
    expected_filed = (row.get("holding_evidence_filed_date") or "").strip()
    fmeta = filing_index.get(rcept)
    if not fmeta:
        return None, "UNVERIFIED_EVIDENCE_RECEIPT", "FILING_METADATA_MISMATCH"
    f_corp, f_period, f_filed, f_verified = fmeta
    if (not f_verified) or (f_corp != expected_corp) or (f_period != period) or (expected_filed and f_filed != expected_filed):
        return None, "UNVERIFIED_EVIDENCE_RECEIPT", "FILING_METADATA_MISMATCH"

    if not src_rel:
        return None, "UNVERIFIED_EVIDENCE_RECEIPT", "MISSING_SOURCE_FILE"
    src_path = src_rel if os.path.isabs(src_rel) else os.path.join(hold_dir, src_rel)
    if not os.path.isfile(src_path):
        return None, "UNVERIFIED_EVIDENCE_RECEIPT", "MISSING_SOURCE_FILE"

    declared_sha = (row.get("holding_evidence_sha256") or "").strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", declared_sha):
        return None, "UNVERIFIED_EVIDENCE_RECEIPT", "SHA256_MISMATCH"
    raw_bytes = open(src_path, "rb").read()
    actual_sha = hashlib.sha256(raw_bytes).hexdigest().lower()
    if actual_sha != declared_sha:
        return None, "UNVERIFIED_EVIDENCE_RECEIPT", "SHA256_MISMATCH"

    quote = re.sub(r"\s+", " ", (row.get("holding_evidence_quote") or "")).strip()
    if len(quote) < 4:
        return None, "UNVERIFIED_EVIDENCE_RECEIPT", "QUOTE_NOT_FOUND"
    doc_text = _decode_primary_text(raw_bytes)
    idx = doc_text.find(quote)
    if idx < 0:
        return None, "UNVERIFIED_EVIDENCE_RECEIPT", "QUOTE_NOT_FOUND"

    if not holding_statement_supported(doc_text, quote):
        return None, "UNVERIFIED_EVIDENCE_RECEIPT", "QUOTE_SEMANTIC_REJECTED"

    return f_filed, "VERIFIED_EVIDENCE_RECEIPT", "VERIFIED"


def iso(d):
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}" if d else None


def flush(con, rows, table):
    if not rows:
        return
    con.register("batch_df", pl.DataFrame(rows, schema=FV_SCHEMA).to_arrow())
    try:
        con.execute(f"INSERT INTO {table} BY NAME SELECT * FROM batch_df")
    except duckdb.CatalogException:
        con.execute(f"CREATE TABLE {table} AS SELECT * FROM batch_df")
    con.unregister("batch_df")
    rows.clear()


# 격리 원장 → 조회 연결표 (G5A-REAUDIT-FIX-001 의무 4). 파일마다 어디에 연결되는지(또는 왜 조회와 무관한지)를 명시한다.
#   QC       : q_ 테이블로 읽혀 qc_strict_value_asof 에 쓰인다(사후 판정)
#   PIT      : 같은 규칙을 시점별로 다시 계산한 pit_flag_history 가 strict_value_asof 에 쓰인다(원장 파일은 비교·감사용)
#   NONE     : 조회에 쓰지 않는 문서·검토용 파일(사유 명시)
LEDGER_WIRING = (
    # (파일, 적재 테이블, 연결 매크로, 구분, 사유)
    ("accounting_quarantine.csv", "q_accounting", "qc_strict_value_asof", "QC", "사후 회계 불일치 원장; 시점별 판정은 pit_flag_history ACCOUNTING_MISMATCH"),
    ("core_strict_flags.parquet", "q_scope_mixed", "qc_strict_value_asof", "QC", "scope_mixed 열만 적재; 시점별 판정은 pit_flag_history SCOPE_MIXED"),
    ("unit_scan_quarantine.csv", "q_unit_scan", "qc_strict_value_asof", "QC", "범위·통화 키; 시점별 판정은 pit_flag_history UNIT_SCAN"),
    ("magnitude_report_quarantine.csv", "q_magnitude_report", "qc_strict_value_asof", "QC", "크기 이상 보고서 13건; 시점별 판정은 pit_flag_history MAGNITUDE"),
    ("magnitude_quarantine.csv", None, None, "NONE", "값 단위 원천 위치 원장. 해당 값은 build_l2 가 L2 에 넣지 않는다(leak_antijoin.json 이 증명) — 조회 대상 값이 없음"),
    ("scope_transition_ledger.csv", None, None, "NONE", "연결·별도 전환 기간 기록(문서). 격리 판정은 SCOPE_MIXED 가 한다"),
    ("unit_scan_review.csv", None, None, "NONE", "단위 오류 확정 불가 급변 보고서. 격리하지 않고 검토 대상으로만 남긴다(설계)"),
    ("leak_antijoin.json", None, None, "NONE", "격리 키가 표본에 없음을 센 검증 결과 파일"),
)


def main():
    store, L2, M1, G3, G4, FV, HOLD, GUARDS = sys.argv[1:9]
    KRX = sys.argv[9] if len(sys.argv) > 9 and sys.argv[9] not in ("", "-") else None
    LINK_LEDGER = sys.argv[10] if len(sys.argv) > 10 and sys.argv[10] not in ("", "-") else None
    # DB-024 후속(DB024-02 선택 다): 법인 단위 상장 시장 시점 근거 원장(XBRL DEI). 없으면 기존 동작과 같다.
    ENTITY_LEDGER = sys.argv[11] if len(sys.argv) > 11 and sys.argv[11] not in ("", "-") else None
    if os.path.exists(store):
        raise SystemExit(f"{store} exists — 시제품은 새 경로에 재생성한다 (기존 파일 덮어쓰기 금지)")
    # Old L2 is unsafe for this build: composite revenue can bypass core tables.
    def partitions(sub):
        folder = os.path.join(L2, sub)
        return {f for f in os.listdir(folder) if f.endswith(".parquet")} if os.path.isdir(folder) else set()

    value_parts = partitions("values")
    if not value_parts or value_parts != partitions("revenue_composite"):
        raise SystemExit("Revenue quarantine partitions missing/mismatched; rebuild L2 in a fresh directory")
    versions = (pl.scan_parquet(os.path.join(L2, "values", "*.parquet"))
                .select(pl.col("l2_version").unique()).collect()["l2_version"].to_list())
    if versions != ["hef-d01-l2-0.2.1"]:
        raise SystemExit(f"Unexpected L2 versions {versions}; rebuild with revenue guard")
    con = duckdb.connect(store, config={"memory_limit": "2GB", "threads": 2})
    ci = json.load(open(os.path.join(M1, "company_info.json"), encoding="utf-8"))
    fp = json.load(open(os.path.join(M1, "filings_periodic.json"), encoding="utf-8"))

    links = pl.read_csv(os.path.join(G3, "corp_code_links.csv"), schema_overrides={"stock_code": pl.String, "corp_code": pl.String})
    grades = pl.read_csv(os.path.join(G4, "identity_grades.csv"), schema_overrides={"stock_code": pl.String, "corp_code": pl.String})
    m561 = pl.DataFrame([{"stock_code": c["stock_code"], "slug": s, "corp_code_561": c["corp_code"], "acc_mt": c.get("acc_mt")}
                         for s, c in ci.items()])
    entity = (links.select(["stock_code", "corp_code", pl.col("corp_name").alias("dart_name"), "bulk_latest_name", "bulk_last_seen"])
              .join(grades.select(["stock_code", "grade", "types"]), on="stock_code", how="left")
              .join(m561, on="stock_code", how="full", coalesce=True)
              .with_columns((pl.col("corp_code_561").is_not_null() & pl.col("corp_code").is_not_null() &
                             (pl.col("corp_code_561") != pl.col("corp_code"))).alias("corp_code_conflict")))
    # G5-AUDIT A08: VERIFIED_CURRENT_LINK 는 '현재' 연결이다. 과거 시점 법인 식별은 기존 561(fshist 가 corp_code 단위 이력)만 근거가 있다.
    entity = entity.with_columns(pl.when(pl.col("corp_code_561").is_not_null()).then(pl.lit("FSHIST_CORP_CODE"))
                                 .otherwise(pl.lit("CURRENT_LINK_ONLY")).alias("historical_identity_status"))
    # 지주사 근거(holding_split.py): 일괄 근거 CSV 에는 공시 판본·원문 해시가 없다.
    # P0-01: 실제 원천 공시 파일 바이트 SHA-256 재계산·원문 문구 실재 및 의미·공시 메타 일치가 모두 검증된 경우에만 VERIFIED_EVIDENCE_RECEIPT 승격.
    hold_raw = pl.read_csv(HOLD, schema_overrides={
        "stock_code": pl.String,
        "evidence_rcept_no": pl.String,
        "evidence_corp_code": pl.String,
        "evidence_quote": pl.String,
        "evidence_sha256": pl.String,
        "evidence_source_path": pl.String,
        "evidence_filed_date": pl.String,
    })
    hold_cols = ["stock_code", "holding_from_period", pl.col("holding_known_from").alias("holding_known_from_rule")]
    for src_col, dst_col in (
        ("evidence_rcept_no", "holding_evidence_rcept_no"),
        ("evidence_corp_code", "holding_evidence_corp_code"),
        ("evidence_quote", "holding_evidence_quote"),
        ("evidence_sha256", "holding_evidence_sha256"),
        ("evidence_source_path", "holding_evidence_source_path"),
        ("evidence_filed_date", "holding_evidence_filed_date"),
    ):
        if src_col in hold_raw.columns:
            hold_cols.append(pl.col(src_col).cast(pl.String).alias(dst_col))
        else:
            hold_cols.append(pl.lit(None, dtype=pl.String).alias(dst_col))
    hold = hold_raw.select(hold_cols)
    entity = entity.join(hold, on="stock_code", how="left")

    frows = []
    filing_index = {}  # DB-024: rcept_no -> (corp_code, period_end, filed_date, publication_verified) | None(모호)
    for slug, lst in fp.items():
        for r in lst:
            c = classify_title(r[2])
            tags = c[2] if c else []
            ym = c[1] if c else None  # 'YYYY.MM'
            pe = f"{ym[:4]}-{ym[5:7]}-{LAST_DAY[ym[5:7]]}" if ym and ym[5:7] in LAST_DAY else None
            # 값을 바꿀 수 있는 공시: 원본(태그 없음), 기재정정, 알 수 없는 태그. 첨부정정·첨부추가는 재무제표 값 변경이 아니다.
            bearing = bool(c) and (not tags or "기재정정" in tags or any(t not in KNOWN_TAGS for t in tags))
            cc = ci.get(slug, {}).get("corp_code")
            sc = ci.get(slug, {}).get("stock_code")
            fdate = iso(r[1])
            pub_ver = date_supported(r[0], r[1])
            frows.append({"slug": slug, "corp_code": cc, "stock_code": sc,
                          "rcept_no": r[0], "filed_date": fdate, "title": r[2], "has_amend_tag": r[2].startswith("["), "publication_verified": pub_ver,
                          "period_end": pe, "value_bearing": bearing})
            meta = (cc, pe, fdate, pub_ver)
            if r[0] in filing_index and filing_index[r[0]] != meta:
                filing_index[r[0]] = None  # 같은 접수번호가 다른 법인·기간으로 중복 → 모호, 근거로 쓰지 않음
            elif r[0] not in filing_index:
                filing_index[r[0]] = meta
    con.register("filing_df", pl.DataFrame(frows).to_arrow())
    con.execute("CREATE TABLE filing AS SELECT * FROM filing_df")

    hold_dir = os.path.dirname(os.path.abspath(HOLD))
    hk_from, hk_basis, hk_status = [], [], []
    for erow in entity.iter_rows(named=True):
        kf, kb, ks = verify_holding_primary_evidence(erow, hold_dir, filing_index)
        hk_from.append(kf)
        hk_basis.append(kb)
        hk_status.append(ks)
    entity = entity.with_columns([
        pl.Series("holding_known_from", hk_from, dtype=pl.String),
        pl.Series("holding_known_basis", hk_basis, dtype=pl.String),
        pl.Series("holding_verification_status", hk_status, dtype=pl.String),
    ])
    con.register("entity_df", entity.to_arrow())
    con.execute("CREATE TABLE entity AS SELECT * FROM entity_df")
    # DB-024: 지주사 근거는 근거 공시를 낸 법인(접수번호로 검증한 corp_code)에 붙는다. 현재 종목코드로 붙이지 않는다.
    con.execute("""CREATE TABLE holding_by_corp AS
      SELECT coalesce(holding_evidence_corp_code, corp_code_561, corp_code) AS corp_code, holding_from_period, holding_known_from,
             holding_evidence_rcept_no, holding_evidence_sha256
      FROM entity WHERE holding_known_from IS NOT NULL AND holding_verification_status = 'VERIFIED'
      QUALIFY row_number() OVER (PARTITION BY coalesce(holding_evidence_corp_code, corp_code_561, corp_code)
                                 ORDER BY holding_known_from, holding_evidence_rcept_no, holding_from_period) = 1""")
    # DB-024: 법인-증권 연결 근거(효력 구간 + 알려진 날). 재무 사실(fact_version)은 법인 단위 그대로 두고 증권마다 복제하지 않는다.
    krx_rows = []
    if KRX:
        with open(os.path.join(KRX, "krx_listing_intervals.csv"), encoding="utf-8-sig", newline="") as fh:
            krx_rows = list(csv.DictReader(fh))
    link_rows, link_rejected, link_mode = security_links.link_table(ci, LINK_LEDGER, krx_rows)
    SL_COLS = ["corp_code", "stock_code", "security_role", "valid_from", "valid_to", "valid_to_basis", "known_at", "acquired_at",
               "evidence_type", "evidence_ref", "evidence_sha256", "krx_episode_start", "interval_conflict"]
    con.execute("""CREATE TABLE security_link(corp_code VARCHAR, stock_code VARCHAR, security_role VARCHAR, valid_from VARCHAR,
                   valid_to VARCHAR, valid_to_basis VARCHAR, known_at VARCHAR, acquired_at VARCHAR, evidence_type VARCHAR,
                   evidence_ref VARCHAR, evidence_sha256 VARCHAR, krx_episode_start VARCHAR, interval_conflict BOOLEAN)""")
    if link_rows:
        con.executemany(f"INSERT INTO security_link VALUES ({','.join('?' * len(SL_COLS))})", [[r[c] for c in SL_COLS] for r in link_rows])
    con.execute("CREATE TABLE security_link_rejected(corp_code VARCHAR, stock_code VARCHAR, evidence_ref VARCHAR, reason VARCHAR)")
    if link_rejected:
        con.executemany("INSERT INTO security_link_rejected VALUES (?,?,?,?)",
                        sorted((r.get("corp_code") or "", r.get("stock_code") or "", r.get("evidence_ref") or r.get("slug") or "", r["reason"])
                               for r in link_rejected))

    # DB-024 후속: 법인 상장 시장 관찰(XBRL DEI). 종목코드가 없는 근거라 security_link 를 만들지 않는다(법인·증권 분리).
    EL_COLS = elx.LEDGER_COLS
    con.execute("CREATE TABLE entity_listing_observation(" + ", ".join(f"{c} VARCHAR" for c in EL_COLS) + ")")
    entity_listing_mode, entity_listing_load_rejects = "NONE", 0
    if ENTITY_LEDGER:
        el_rows, entity_listing_load_rejects = elx.load_for_store(ENTITY_LEDGER)
        if el_rows:
            con.executemany(f"INSERT INTO entity_listing_observation VALUES ({','.join('?' * len(EL_COLS))})",
                            [[r[c] or None for c in EL_COLS] for r in el_rows])
        with open(ENTITY_LEDGER, "rb") as fh:
            entity_listing_mode = "XBRL_DEI_LEDGER:" + hashlib.sha256(fh.read()).hexdigest()[:16]

    # Resolve the reporting period from the actual receipt. Current fiscal metadata
    # (including company_info.acc_mt and company_info.est_dt) can change years after the filing and must NEVER decide past PIT eligibility.
    # P1-02: 직접 원천 기간(DIRECT_SOURCE_PERIOD)과 직전 사업보고서 12개월 간격 추정(PRIOR_ANNUAL_12M_INTERVAL)을 명시적으로 구분한다.
    receipt_periods = {}
    receipt_dates = {}
    annual_filings = {}
    for slug, filings in fp.items():
        for receipt, filed, title in filings:
            label = classify_title(title)
            if label:
                receipt_periods.setdefault((slug, receipt), set()).add(label[:2])
                receipt_dates.setdefault((slug, receipt), filed)
                if date_supported(receipt, filed) and label[0] == "사업보고서":
                    annual_filings.setdefault(slug, []).append((filed, label[1]))
    for slug in annual_filings:
        annual_filings[slug].sort()

    def source_period(slug, receipt, year, report, period_start=None):
        kind, month = REPORT_CODE[report]
        target_ym = f"{year}.{month}"
        if receipt_periods.get((slug, receipt)) != {(kind, target_ym)}:
            return None, "UNCONFIRMED_FILING_PERIOD", "UNCONFIRMED"
        own_filed = receipt_dates.get((slug, receipt))
        prior_anns = [ym for fd, ym in annual_filings.get(slug, []) if own_filed and fd <= own_filed and ym < target_ym]
        if period_start is not None:
            if report == "11011":
                if period_start != f"{year}-01-01":
                    return None, "SHORT_FISCAL_PERIOD", "SHORT_DIRECT_PERIOD"
                return f"{year}-{month}-{LAST_DAY[month]}", None, "DIRECT_SOURCE_PERIOD"
            if prior_anns:
                prev_ym = max(prior_anns)
                if int(prev_ym[5:7]) != 12:
                    return None, "NON_DEC_FISCAL_YEAR_INTERIM", "NON_DEC_INTERIM"
            if period_start != f"{year}-01-01":
                return None, "SHORT_FISCAL_PERIOD", "SHORT_DIRECT_PERIOD"
            return f"{year}-{month}-{LAST_DAY[month]}", None, "DIRECT_SOURCE_PERIOD"
        if prior_anns:
            prev_ym = max(prior_anns)
            py, pm = int(prev_ym[:4]), int(prev_ym[5:7])
            ty, tm = int(year), int(month)
            if report == "11011":
                span = (ty - py) * 12 + (tm - pm)
                if span < 12:
                    return None, "SHORT_FISCAL_PERIOD", "SHORT_INTERVAL"
                if span > 12:
                    return None, "ABNORMAL_FISCAL_PERIOD_GAP", "ABNORMAL_GAP"
                return f"{year}-{month}-{LAST_DAY[month]}", None, "PRIOR_ANNUAL_12M_INTERVAL"
            elif pm != 12:
                return None, "NON_DEC_FISCAL_YEAR_INTERIM", "NON_DEC_INTERIM"
            return f"{year}-{month}-{LAST_DAY[month]}", None, "INTERIM_AFTER_DEC_ANNUAL"
        if report == "11011":
            return None, "UNCONFIRMED_INITIAL_FISCAL_LENGTH", "UNCONFIRMED_INITIAL"
        return f"{year}-{month}-{LAST_DAY[month]}", None, "INTERIM_NO_PRIOR_ANNUAL"

    rows, cur_ctx = [], {}
    for slug, c in ci.items():
        p = os.path.join(M1, "fshist", f"{slug}.json.gz")
        if not os.path.exists(p):
            continue
        d = json.load(gzip.open(p))
        fil = fp.get(slug, [])
        for k, v in d.items():
            if not isinstance(v, dict) or "std" not in v:
                continue
            y, rc = k.split("_")
            q, mm = Q[rc]
            cur, unit, cur_flag = currency_unit(v.get("cur"))
            cur_ctx[(slug, y, rc)] = cur
            pe, pe_reason, pe_basis = source_period(slug, v["rcept_no"], y, rc, period_start=v.get("period_start"))
            g = grade_version(v["rcept_no"], fil, y, rc) if pe else {
                "grade": "U", "available_at": None, "original_rcept_no": None, "amend_tags": "", "reason": pe_reason}
            gx = grade_version_expost(v["rcept_no"], fil, y, rc) if pe else g
            eligible0 = g["grade"] in ("A2", "A2R", "B") and cur_flag is None
            restriction0 = cur_flag or g["reason"]
            for key, arr in v["std"].items():
                sj, item = key.split("|", 1)
                if arr[0] is None:
                    continue
                # 지주사 매출은 여기서(전체 기간 목록으로) 막지 않는다. 시점별 판정은 strict_value_asof, 사후 판정은 qc_strict_value_asof (CLOSEOUT-002 의무 1)
                eligible, restriction = eligible0, restriction0
                # 자본변동표 값은 자본 구성요소별 변동액이라 손익 계정과 같은 문맥으로 묶지 않는다 (sce_cur)
                role = ("cur_balance" if sj == "BS" else "cur_cum" if sj == "CF" else "sce_cur" if sj == "SCE"
                        else ("cur_3m" if q < 4 else "cur_cum"))
                rows.append({"source": "api_latest", "corp_key": c["corp_code"], "corp_code": c["corp_code"],
                             "stock_code": c["stock_code"], "fiscal_year": int(y), "fiscal_q": q, "period_end": pe,
                             "scope": v["fs"], "statement_raw": sj, "item_code": item,
                             "item_std": item.replace("ifrs_", "ifrs-full_", 1) if item.startswith("ifrs_") else item,
                             "value_kind": role, "value": arr[0], "currency": cur, "unit": unit,
                             "currency_basis": "fshist.cur" if cur else "MISSING", "currency_hint": None, "rcept_no": v["rcept_no"],
                             "original_rcept_no": g["original_rcept_no"], "amend_tags": g["amend_tags"],
                             "published_at": iso(g["available_at"]), "available_at": iso(g["available_at"]),
                             "grade": g["grade"], "grade_reason": g["reason"], "pit_eligible": eligible,
                             "use_restriction": restriction,
                             "source_ref": f"research/m1-data:research/m1/out/fshist/{slug}.json.gz#{k}/{key}",
                             "ingested_at": v.get("fetched"), "transform_version": STORE_VERSION,
                             "grade_expost": gx["grade"], "grade_reason_expost": gx["reason"],
                             "period_length_basis": pe_basis})
            if len(rows) > 200_000:
                flush(con, rows, "fact_version")
    xr = json.load(open(os.path.join(M1, "xbrl_restored.json"), encoding="utf-8"))
    for key, v in xr.items():
        slug, per = key.split("|")
        c = ci.get(slug)
        if not c or not v.get("rcept_no"):
            continue
        y, mm = per[:4], per[4:]
        rc = {"03": "11013", "06": "11012", "09": "11014", "12": "11011"}.get(mm)
        if rc is None:
            continue
        xpe, _, xpe_basis = source_period(slug, v["rcept_no"], y, rc, period_start=v.get("period_start"))
        if xpe is None:
            continue
        g = grade_version(v["rcept_no"], fp.get(slug, []), y, rc)
        gx = grade_version_expost(v["rcept_no"], fp.get(slug, []), y, rc)
        # 원본 XBRL 복원값에는 통화·단위 필드가 없다. 같은 기간 fshist 통화를 가져다 쓰는 상속은 전면 금지한다 (G5A-REAUDIT-FIX-001 의무 2).
        # 같은 기간 통화는 감사용 힌트(currency_hint)로만 남기고 키·조회·적격 판정에는 쓰지 않는다.
        hint, _, _ = currency_unit(cur_ctx.get((slug, y, rc)))
        cur, unit, cur_flag = None, "UNCONFIRMED", "CURRENCY_NOT_IN_SOURCE"
        is_orig = g["grade"] in ("A2", "A2R")
        for scope, facts in (v.get("facts") or {}).items():
            for f, val in (facts or {}).items():
                if val is None:
                    continue
                item = {"rev": "ifrs-full_Revenue", "op": "dart_OperatingIncomeLoss"}[f.split("_")[0]]
                kind = "cur_3m" if f.endswith("_q") and mm != "12" else "cur_cum"
                rows.append({"source": "xbrl_original", "corp_key": c["corp_code"], "corp_code": c["corp_code"],
                             "stock_code": c["stock_code"], "fiscal_year": int(y), "fiscal_q": Q[rc][0],
                             "period_end": f"{y}-{mm}-{LAST_DAY[mm]}", "scope": scope, "statement_raw": "IS",
                             "item_code": item, "item_std": item, "value_kind": kind, "value": val, "currency": cur,
                             "unit": unit, "currency_basis": "NOT_IN_SOURCE", "currency_hint": hint,
                             "rcept_no": v["rcept_no"], "original_rcept_no": g["original_rcept_no"],
                             "amend_tags": g["amend_tags"], "published_at": iso(g["available_at"]),
                             "available_at": iso(g["available_at"]), "grade": "A1" if is_orig else "U",
                             "grade_reason": None if is_orig else (g["reason"] or "RCEPT_NOT_ORIGINAL"),
                             "pit_eligible": is_orig and cur_flag is None,
                             "use_restriction": cur_flag or (None if is_orig else "RCEPT_NOT_ORIGINAL"),
                             "source_ref": f"research/m1-data:research/m1/out/xbrl_restored.json#{key}/{scope}/{f}; Release m1-raw",
                             "ingested_at": None, "transform_version": STORE_VERSION,
                             "grade_expost": "A1" if gx["grade"] in ("A2", "A2R") else "U", "grade_reason_expost": gx["reason"],
                             "period_length_basis": xpe_basis})
    flush(con, rows, "fact_version")

    t = json.load(open(FV, encoding="utf-8"))
    crow = []
    for slug, vers in t["cos"].items():
        for r in vers:
            src, scope_lbl, cur = r["key"].split("|")
            for m, val in (r.get("x") or {}).items():
                crow.append({"source": "card_first_seen", "slug": slug, "corp_code": ci.get(slug, {}).get("corp_code"),
                             "period_label": r["p"], "origin_source": src,
                             "scope": {"연결": "CFS", "별도": "OFS"}.get(scope_lbl, scope_lbl), "currency": cur,
                             "metric": m, "value_eok_rounded": val, "available_at": r.get("available_at"),
                             "published_at": r.get("published_at"), "basis": r.get("basis"),
                             "revision_id": r.get("revision_id"), "content_hash": r.get("content_hash"),
                             "source_ref": f"hef-t01/reopen-pit:data/pit/fin_versions.json#{r.get('revision_id')}",
                             "use_restriction": "CARD_UNITS_EOK_ROUNDED; FIRST_SEEN_ONLY"})
    con.register("card_df", pl.DataFrame(crow, infer_schema_length=None).to_arrow())
    con.execute("CREATE TABLE card_version AS SELECT * FROM card_df")

    l2v = os.path.join(os.path.abspath(L2), "values", "*.parquet")
    con.execute(f"""CREATE VIEW bulk_latest AS
      SELECT 'bulk_latest' AS source,
             CASE WHEN e.grade='VERIFIED_CURRENT_LINK' AND NOT coalesce(e.corp_code_conflict,false) THEN e.corp_code
                  ELSE 'UNRESOLVED:' || v.stock_code END AS corp_key,
             e.corp_code, v.stock_code, e.grade AS identity_grade, v.file_year, v.file_q, v.period_end, v.fy_end_month,
             v.report_type, v.scope, v.statement, v.item_code, v.item_std, v.role AS value_kind, v.value_int AS value,
             v.currency, v.currency || '_base_unit' AS unit, v.rcept_no, NULL::VARCHAR AS available_at,
             'BULK' AS grade, v.pit_eligible, v.use_restriction, v.value_version, v.src_sha256, v.l1_refs AS source_ref,
             v.parser_version, v.l2_version AS transform_version
      FROM read_parquet('{l2v}') v LEFT JOIN entity e USING (stock_code)""")
    for name in ("core_conflicts", "scope_switches"):
        con.execute(f"CREATE VIEW q_{name} AS SELECT * FROM read_parquet('{os.path.abspath(L2)}/{name}.parquet')")
    con.execute(f"CREATE VIEW q_identity_unresolved AS SELECT * FROM read_parquet('{os.path.abspath(L2)}/identity_unresolved/*.parquet')")
    con.execute(f"CREATE VIEW q_revenue_composite AS SELECT * FROM read_parquet('{os.path.abspath(L2)}/revenue_composite/*.parquet')")
    con.execute("CREATE VIEW q_currency_unconfirmed AS SELECT * FROM fact_version WHERE use_restriction='CURRENCY_UNCONFIRMED'")
    con.execute("CREATE VIEW q_entity_conflicts AS SELECT * FROM entity WHERE corp_code_conflict")
    con.execute(f"""CREATE VIEW latest_view AS
      WITH u AS (
        SELECT {KEY}, value, source FROM fact_version WHERE source='api_latest' AND period_end IS NOT NULL AND currency IS NOT NULL
        UNION ALL
        SELECT {KEY}, value, source FROM bulk_latest)
      SELECT {KEY},
             CASE WHEN count(DISTINCT value)=1 THEN min(value) END AS value,
             CASE WHEN count(DISTINCT value)=1 THEN 'OK' ELSE 'CONFLICT' END AS status,
             list(DISTINCT source ORDER BY source) AS sources, list(DISTINCT value) AS candidate_values
      FROM u GROUP BY ALL""")
    con.execute(VALUE_ASOF_SQL)
    # ------------------------------------------------------------------------------------------------------------------
    # 격리는 두 층으로 나눈다 (G5A-REAUDIT-FIX-001 의무 1).
    #  (가) 시점별 PIT 판정 pit_flag_history — 그 시점에 공시되어 있던 값만으로 규칙을 계산한 구간 이력. strict_value_asof(t) 가 쓴다.
    #  (나) 사후 QC 원장 q_* — 전체 기간 데이터를 보고 만든 판정(이웃 값이 t 이후일 수 있음). qc_strict_value_asof(t) 만 쓴다.
    #       연구 표본을 사후에 정리할 때만 쓰고 시점 t 의 정보로 취급하지 않는다.
    # ------------------------------------------------------------------------------------------------------------------
    n_flags = pit_flags.build(con)
    G = os.path.abspath(GUARDS)
    con.execute(f"""CREATE TABLE q_accounting AS
      SELECT stock_code::VARCHAR AS stock_code, scope, period_end, currency, kind
      FROM read_csv('{G}/accounting_quarantine.csv', header=true, types={{'stock_code': 'VARCHAR'}})""")
    con.execute(f"""CREATE TABLE q_unit_scan AS
      SELECT DISTINCT stock_code::VARCHAR AS stock_code, scope::VARCHAR AS scope, currency::VARCHAR AS currency, period_end::VARCHAR AS period_end
      FROM read_csv('{G}/unit_scan_quarantine.csv', header=true, types={{'stock_code': 'VARCHAR', 'scope': 'VARCHAR', 'currency': 'VARCHAR', 'period_end': 'VARCHAR'}})""")
    con.execute(f"""CREATE TABLE q_magnitude_report AS
      SELECT DISTINCT stock_code::VARCHAR AS stock_code, period_end::VARCHAR AS period_end
      FROM read_csv('{G}/magnitude_report_quarantine.csv', header=true, types={{'stock_code': 'VARCHAR', 'period_end': 'VARCHAR'}})
      WHERE stock_code IS NOT NULL AND stock_code <> ''""")
    con.execute(f"""CREATE TABLE q_scope_mixed AS
      SELECT DISTINCT stock_code, period_end FROM read_parquet('{G}/core_strict_flags.parquet') WHERE scope_mixed""")
    # 법인 동일성 미확정 종목(IDENTITY_OPEN): 사후 QC. KRX 검토 파일이 없으면 비어 있다(판정 근거 없음).
    con.execute("CREATE TABLE q_identity_open(stock_code VARCHAR)")
    if KRX:
        with open(os.path.join(KRX, "krx_identity_review.csv"), encoding="utf-8-sig", newline="") as fh:
            _, open_rows = identity_rules.split(list(csv.DictReader(fh)))
        if open_rows:
            con.executemany("INSERT INTO q_identity_open VALUES (?)", [(r["stock_code"],) for r in open_rows])
    # The bulk identity snapshot has no historical release date. Derive the
    # PIT population from the dated DART filing series. Keep the current
    # snapshot and its conflict flags for retrospective QC.
    con.execute("""CREATE TABLE legal_observation(corp_code VARCHAR, receipt VARCHAR, public_date VARCHAR,
                   effective_date VARCHAR, legal_class VARCHAR, source_sha256 VARCHAR)""")
    con.executemany("INSERT INTO legal_observation VALUES (?, ?, ?, ?, ?, ?)", LEGAL_OBSERVATIONS)
    # DB-024: 시점 t 의 법인-증권 연결. 효력 구간 valid_from <= t < valid_to, 알려진 날 known_at < t (공시 조회의 filed_date < t 와 같다).
    #  valid_to·acquired_at 는 t 이후에 정해질 수 있는 값이라 출력하지 않는다. 근거가 t 이후에 생긴 연결은 아예 보이지 않는다.
    #  보류(hold_reason): 근거가 상장 구간을 넘는 주장(INTERVAL_CONFLICT), 한 종목코드를 두 법인 이상이 주장, 한 법인의 주 증권 후보가 둘 이상.
    #  보류된 연결로는 상장 여부를 판단하지 않는다(임의 선택 금지). 법인의 재무 사실은 보류와 무관하게 남는다.
    con.execute("""CREATE MACRO security_link_asof(t) AS TABLE
      WITH cand AS (
        SELECT * FROM security_link
        WHERE known_at < t AND valid_from <= t AND (valid_to IS NULL OR valid_to > t)
      ), pairs AS (
        SELECT corp_code, stock_code, security_role, bool_or(interval_conflict) AS interval_conflict,
               min(valid_from) AS valid_from, min(known_at) AS known_at,
               string_agg(DISTINCT evidence_type, '+' ORDER BY evidence_type) AS evidence_types,
               min(evidence_ref) AS evidence_ref, min(evidence_sha256) AS evidence_sha256, count(*) AS evidence_rows
        FROM cand GROUP BY corp_code, stock_code, security_role
      ), corp_per_stock AS (
        SELECT stock_code, count(DISTINCT corp_code) AS n FROM pairs GROUP BY stock_code
      ), primary_per_corp AS (
        SELECT corp_code, count(DISTINCT stock_code) AS n FROM pairs WHERE security_role = 'PRIMARY' GROUP BY corp_code
      )
      SELECT p.corp_code, p.stock_code, p.security_role, p.valid_from, p.known_at, p.evidence_types, p.evidence_ref,
             p.evidence_sha256, p.evidence_rows,
             CASE WHEN p.interval_conflict THEN 'INTERVAL_CONFLICT'
                  WHEN s.n > 1 THEN 'SECURITY_CLAIMED_BY_MULTIPLE_CORPS'
                  WHEN p.security_role = 'PRIMARY' AND c.n > 1 THEN 'MULTIPLE_PRIMARY_CANDIDATES' END AS hold_reason
      FROM pairs p JOIN corp_per_stock s ON s.stock_code = p.stock_code
      LEFT JOIN primary_per_corp c ON c.corp_code = p.corp_code""")
    # DB-024: 시점 t 의 공시 모집단은 법인(corp_code) 단위다. 종목코드는 그 시점에 근거가 있는 연결만 붙이고(없으면 NULL),
    #  연결 실패로 법인을 빼지 않는다. 한 법인이 둘 이상의 원천 폴더(slug)에 나오면 입력 식별이 모호하므로 뺀다(기존 규칙과 같은 취지).
    con.execute("""CREATE MACRO filing_entities_asof(t) AS TABLE
      WITH observed AS (
        SELECT DISTINCT slug, corp_code FROM filing
        WHERE corp_code IS NOT NULL
          AND value_bearing AND filed_date < t
          AND regexp_full_match(rcept_no, '[0-9]{14}')
          AND publication_verified AND try_cast(filed_date AS DATE) IS NOT NULL
      ), corps AS (
        SELECT corp_code FROM observed GROUP BY corp_code HAVING count(DISTINCT slug) = 1
      ), lk AS (SELECT * FROM security_link_asof(t)),
      prim AS (
        SELECT corp_code, min(stock_code) AS stock_code FROM lk
        WHERE security_role = 'PRIMARY' AND hold_reason IS NULL GROUP BY corp_code
      ), held AS (
        SELECT corp_code, min(hold_reason) AS hold_reason FROM lk WHERE hold_reason IS NOT NULL GROUP BY corp_code
      ), anylink AS (SELECT DISTINCT corp_code FROM lk)
      SELECT p.stock_code, c.corp_code,
             CASE WHEN p.corp_code IS NOT NULL THEN 'LINKED'
                  WHEN a.corp_code IS NOT NULL THEN 'HELD'
                  ELSE 'NO_LINK_EVIDENCE_AT_ASOF' END AS security_link_status,
             CASE WHEN p.corp_code IS NOT NULL THEN NULL
                  WHEN a.corp_code IS NOT NULL THEN coalesce(h.hold_reason, 'NO_PRIMARY_SECURITY')
                  ELSE 'NO_LINK_EVIDENCE_AT_ASOF' END AS security_hold_reason
      FROM corps c LEFT JOIN prim p ON p.corp_code = c.corp_code LEFT JOIN held h ON h.corp_code = c.corp_code
      LEFT JOIN anylink a ON a.corp_code = c.corp_code""")
    # DB-024 후속: 시점 t 의 법인 상장 시장. 거절 없는 관찰 중 known_at < t 인 가장 최근 접수일의 것, 나이 MAX_AGE_DAYS 이하.
    #  그 날 관찰끼리 시장 구분이 다르면 CONFLICT(상장으로 보지 않음). 더 오래된 관찰로 되돌아가지 않는다(최근 관찰이 우선).
    #  한계: 상장폐지 뒤 다음 공시 전까지(최대 MAX_AGE_DAYS)는 마지막 관찰의 상장 상태가 남는다.
    con.execute(f"""CREATE MACRO entity_listing_asof(t) AS TABLE
      WITH ok AS (
        SELECT * FROM entity_listing_observation
        WHERE reject_reason IS NULL AND known_at < t
          AND date_diff('day', CAST(known_at AS DATE), CAST(t AS DATE)) <= {elx.MAX_AGE_DAYS}
      ), last_day AS (
        SELECT corp_code, max(known_at) AS known_at FROM ok GROUP BY corp_code
      )
      SELECT o.corp_code,
             CASE WHEN count(DISTINCT o.market_class) > 1 THEN 'CONFLICT' ELSE min(o.market_class) END AS market_class,
             o.known_at, max(o.observed_period_end) AS observed_period_end, min(o.rcept_no) AS rcept_no,
             min(o.evidence_ref) AS evidence_ref, min(o.evidence_sha256) AS evidence_sha256, count(*) AS evidence_rows
      FROM ok o JOIN last_day d ON d.corp_code = o.corp_code AND d.known_at = o.known_at
      GROUP BY o.corp_code, o.known_at""")
    con.execute("""CREATE MACRO entity_class_asof(t) AS TABLE
      WITH known AS (
        SELECT o.* FROM legal_observation o
        WHERE o.public_date < t AND o.effective_date <= t
          AND EXISTS (SELECT 1 FROM filing p WHERE p.corp_code=o.corp_code AND p.rcept_no=o.receipt
                      AND p.filed_date=o.public_date AND p.publication_verified)
        QUALIFY row_number() OVER (PARTITION BY o.corp_code ORDER BY o.public_date DESC, o.receipt DESC) = 1
      )
      SELECT f.stock_code, f.corp_code, coalesce(k.legal_class, 'UNCONFIRMED') AS entity_class,
             k.public_date AS class_disclosed_on, k.effective_date AS class_effective_from,
             k.receipt AS class_receipt, k.source_sha256 AS class_source_sha256,
             CASE WHEN e.holding_known_from IS NOT NULL AND e.holding_known_from < t THEN 'HOLDING' ELSE 'UNCONFIRMED' END AS screening_class,
             CASE WHEN e.holding_known_from IS NOT NULL AND e.holding_known_from < t THEN e.holding_from_period END AS holding_from_period,
             CASE WHEN e.holding_known_from IS NOT NULL AND e.holding_known_from < t THEN e.holding_known_from END AS holding_known_from,
             CASE WHEN e.holding_known_from IS NOT NULL AND e.holding_known_from < t THEN e.holding_evidence_rcept_no END AS screening_receipt,
             CASE WHEN e.holding_known_from IS NOT NULL AND e.holding_known_from < t THEN e.holding_evidence_sha256 END AS screening_source_sha256,
             CASE
               WHEN e.holding_known_from IS NOT NULL AND e.holding_known_from < t THEN 'HOLDING_EXCLUDED'
               WHEN coalesce(k.legal_class, 'UNCONFIRMED') = 'GENERAL' THEN 'CONFIRMED_OPERATING'
               ELSE 'UNCONFIRMED'
             END AS revenue_comparability_status,
             f.security_link_status, f.security_hold_reason
      FROM filing_entities_asof(t) f LEFT JOIN known k ON f.corp_code=k.corp_code
      LEFT JOIN holding_by_corp e ON e.corp_code = f.corp_code""")
    # (가) 시점별 PIT 강제 조회 — t 이전에 알 수 있던 격리만 적용한다. 미래 공시가 더해져도 t 시점 결과는 변하지 않는다.
    #  - 정정 미복원·충돌(status != OK)
    #  - 지주사 매출: 근거 기간 이후 기간의 매출이면서 근거 공시가 t 이전(holding_known_from < t)인 것만. 근거 기간 이전 매출은 일반 기업 매출이다.
    #  - pit_flag_history 의 회계 불일치·단위 오류·크기 이상·범위 혼합
    con.execute("""CREATE MACRO strict_value_asof(t) AS TABLE
      SELECT v.* FROM value_asof(t) v
      JOIN entity_class_asof(t) en ON en.corp_code = v.corp_key
      WHERE v.status = 'OK'
        AND NOT (v.item_std = 'ifrs-full_Revenue' AND en.holding_known_from IS NOT NULL AND en.holding_known_from < t
                 AND v.period_end >= en.holding_from_period)
        AND NOT EXISTS (SELECT 1 FROM pit_flag_history f
                        WHERE f.corp_key = v.corp_key AND f.period_end = v.period_end
                          AND (f.scope = '*' OR f.scope = v.scope) AND (f.currency = '*' OR f.currency = v.currency)
                          AND f.flagged_from < t AND (f.flagged_until IS NULL OR f.flagged_until >= t))""")
    # (가-2) P0-02: M1 성장률·수익성 연구 적격 PIT 조회 — 일반 PIT(strict_value_asof)와 사후 QC(qc_strict_value_asof)에서 명시적으로 분리한다.
    #  - 원본 재무 데이터는 삭제하지 않으며, 현재 지주사 목록이나 사후 QC 원장(q_*)을 절대 사용하지 않는다.
    #  - 매출(ifrs-full_Revenue)은 당시(t 이전) 검증된 1차 공시 자료로 매출 정의 비교 가능성(CONFIRMED_OPERATING)이 확인된 경우에만 연구 적격 승인한다.
    con.execute("""CREATE MACRO research_eligible_value_asof(t) AS TABLE
      SELECT v.*, en.revenue_comparability_status
      FROM strict_value_asof(t) v
      JOIN entity_class_asof(t) en ON en.corp_code = v.corp_key
      WHERE v.item_std <> 'ifrs-full_Revenue'
         OR en.revenue_comparability_status = 'CONFIRMED_OPERATING'""")
    # 사후 판본 모호 원장: 전체 이력으로 보면 미확인 태그·복수 원공시 때문에 U 인 기간(시점 판정으로는 적격이었던 값 포함).
    con.execute("""CREATE TABLE q_version_expost AS
      SELECT DISTINCT corp_key, period_end, grade_reason_expost AS reason FROM fact_version
      WHERE period_end IS NOT NULL AND grade_expost = 'U' AND grade_reason_expost IN ('UNKNOWN_AMEND_TAG', 'MULTIPLE_ORIGINALS')""")
    # (나) 사후 QC 조회 — (가)에 전체 기간 원장(회계·단위 오류·크기·범위 혼합·식별 미확정·판본 모호·지주사 매출 정의)을 더한다. 시점 t 의 정보가 아니다.
    con.execute("""CREATE MACRO qc_strict_value_asof(t) AS TABLE
      SELECT v.* FROM strict_value_asof(t) v
      JOIN entity en ON coalesce(en.corp_code_561, en.corp_code) = v.corp_key
      WHERE NOT (v.item_std = 'ifrs-full_Revenue' AND en.holding_from_period IS NOT NULL AND v.period_end >= en.holding_from_period)
        AND NOT EXISTS (SELECT 1 FROM q_version_expost x WHERE x.corp_key = v.corp_key AND x.period_end = v.period_end)
        AND NOT EXISTS (SELECT 1 FROM q_accounting a WHERE a.stock_code = en.stock_code AND a.scope = v.scope
                        AND a.period_end = v.period_end AND a.currency = v.currency)
        AND NOT EXISTS (SELECT 1 FROM q_scope_mixed m WHERE m.stock_code = en.stock_code AND m.period_end = v.period_end)
        AND NOT EXISTS (SELECT 1 FROM q_unit_scan u WHERE u.stock_code = en.stock_code AND u.period_end = v.period_end
                        AND u.scope = v.scope AND u.currency = v.currency)
        AND NOT EXISTS (SELECT 1 FROM q_magnitude_report g WHERE g.stock_code = en.stock_code AND g.period_end = v.period_end)
        AND NOT EXISTS (SELECT 1 FROM q_identity_open o WHERE o.stock_code = en.stock_code)""")
    if KRX:
        # 시점 t 의 KRX 상장 종목. 이전상장은 상장 중단이 아니고, 폐지일 당일은 상장이 아니다. 거래정지는 반영하지 못한다.
        K = os.path.abspath(KRX)
        con.execute(f"""CREATE TABLE krx_listing AS
          SELECT stock_code::VARCHAR AS stock_code, "start"::VARCHAR AS start_date, "end"::VARCHAR AS end_date, start_known, end_kind
          FROM read_csv('{K}/krx_listing_intervals.csv', header=true, types={{'stock_code': 'VARCHAR', 'start': 'VARCHAR', 'end': 'VARCHAR'}})""")
        con.execute(f"""CREATE TABLE krx_identity AS
          SELECT * FROM read_csv('{K}/krx_identity_classes.csv', header=true, types={{'stock_code': 'VARCHAR'}})""")
        con.execute("""CREATE MACRO listed_asof(t) AS TABLE
          SELECT DISTINCT stock_code FROM krx_listing WHERE start_date <= t AND (end_date IS NULL OR end_date > t)""")
        # 분석 유니버스: 강제 조회에서 그 시점에 KRX 상장 중이 아니던 종목(폐지 후 비상장 공시, 상장 전 공시)을 더 뺀다.
        # DB-024: 상장 여부는 시점 t 에 근거가 있고 보류되지 않은 연결 증권(보통주·우선주 어느 것이든)으로만 판단한다.
        #  재무 행은 법인 단위 한 번만 나온다(증권이 여럿이어도 복제하지 않음). 현재 종목코드로 과거를 채우지 않는다.
        con.execute("""CREATE MACRO listed_corps_asof(t) AS TABLE
          SELECT DISTINCT l.corp_code FROM security_link_asof(t) l
          WHERE l.hold_reason IS NULL AND l.stock_code IN (SELECT stock_code FROM listed_asof(t))""")
        # DB-024 후속: 시점 t 의 상장 법인과 판단 근거.
        #  SECURITY_KRX     연결 상태 LINKED 이고 연결 증권이 t 시점 KRX 상장 구간 안 (기존 경로, 우선)
        #  ENTITY_XBRL_DEI  t 이전에 알려진 증권 연결 근거가 하나도 없는 법인만(효력 구간과 무관. 증권 근거가 있으면 그 판단만 쓴다:
        #                   KRX 로 폐지가 확인된 증권을 법인 관찰로 되살리지 않음), 날짜 있는 상장 시장 관찰이 KOSPI·KOSDAQ.
        #                   보류(HELD) 법인은 어느 경로로도 넣지 않는다. 종목코드는 붙이지 않는다(근거에 없음).
        con.execute(f"""CREATE MACRO listed_entities_asof(t) AS TABLE
          SELECT f.corp_code, 'SECURITY_KRX' AS listing_basis, NULL::VARCHAR AS market_class, NULL::VARCHAR AS listing_known_at,
                 NULL::VARCHAR AS listing_rcept_no
          FROM filing_entities_asof(t) f
          WHERE f.security_link_status = 'LINKED' AND f.corp_code IN (SELECT corp_code FROM listed_corps_asof(t))
          UNION ALL
          SELECT f.corp_code, 'ENTITY_XBRL_DEI', e.market_class, e.known_at, e.rcept_no
          FROM filing_entities_asof(t) f JOIN entity_listing_asof(t) e ON e.corp_code = f.corp_code
          WHERE f.security_link_status = 'NO_LINK_EVIDENCE_AT_ASOF' AND e.market_class IN {elx.LISTED_CLASSES!r}
            AND f.corp_code NOT IN (SELECT corp_code FROM security_link WHERE known_at < t)""")
        con.execute("""CREATE MACRO strict_listed_value_asof(t) AS TABLE
          SELECT v.* FROM strict_value_asof(t) v
          WHERE v.corp_key IN (SELECT corp_code FROM listed_entities_asof(t))""")
        con.execute("""CREATE MACRO research_eligible_listed_value_asof(t) AS TABLE
          SELECT v.* FROM research_eligible_value_asof(t) v
          WHERE v.corp_key IN (SELECT corp_code FROM listed_entities_asof(t))""")
        # 사후 QC 전용: 현재 연결(entity.stock_code)을 쓴다. 시점 t 의 정보가 아니며 PIT 표본에 쓰지 않는다.
        con.execute("""CREATE MACRO qc_strict_listed_value_asof(t) AS TABLE
          SELECT v.* FROM qc_strict_value_asof(t) v
          JOIN entity en ON coalesce(en.corp_code_561, en.corp_code) = v.corp_key
          WHERE en.stock_code IN (SELECT stock_code FROM listed_asof(t))""")
    # NULL 우회 차단 (CLOSEOUT-002 의무 4): currency_basis 가 NULL 이면 '<>' 비교가 NULL 이 되어 걸리지 않으므로 IS DISTINCT FROM 을 쓴다.
    # pit_eligible 자체가 NULL 인 값도 허용하지 않는다(적격 여부가 정해지지 않은 값).
    bad = con.execute(CURRENCY_GUARD_SQL).fetchone()[0]
    if bad:
        raise SystemExit(f"통화 근거가 원천(fshist.cur)이 아닌 pit_eligible 값 {bad}행 — 통화 상속 금지 위반")
    nul = con.execute("SELECT count(*) FROM fact_version WHERE pit_eligible IS NULL").fetchone()[0]
    if nul:
        raise SystemExit(f"pit_eligible 이 NULL 인 값 {nul}행 — 적격 판정 누락")
    con.execute("CREATE TABLE ledger_wiring(ledger_file VARCHAR, table_name VARCHAR, macro_name VARCHAR, kind VARCHAR, reason VARCHAR, rows BIGINT)")
    for f, t, m, k, why in LEDGER_WIRING:
        n = con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] if t else None
        con.execute("INSERT INTO ledger_wiring VALUES (?,?,?,?,?,?)", [f, t, m, k, why, n])
    con.execute("CREATE TABLE store_meta AS SELECT ? AS store_version, now() AS built_at, ? AS krx_included, ? AS link_evidence_mode, "
                "? AS entity_listing_mode, ? AS entity_listing_version, ? AS entity_listing_max_age_days, ? AS entity_listing_load_rejects",
                [STORE_VERSION, bool(KRX), link_mode, entity_listing_mode, elx.VERSION, elx.MAX_AGE_DAYS, entity_listing_load_rejects])
    stats = {r[0]: r[1] for r in con.execute(
        "SELECT source, count(*) FROM fact_version GROUP BY 1 UNION ALL SELECT 'card_first_seen', count(*) FROM card_version "
        "UNION ALL SELECT 'entity', count(*) FROM entity UNION ALL SELECT 'filing', count(*) FROM filing").fetchall()}
    stats["api_latest_by_grade"] = dict(con.execute("SELECT grade, count(*) FROM fact_version WHERE source='api_latest' GROUP BY 1").fetchall())
    stats["grade_reasons_U"] = dict(con.execute("SELECT coalesce(grade_reason,'-'), count(*) FROM fact_version WHERE grade='U' GROUP BY 1").fetchall())
    stats["period_length_basis"] = dict(con.execute("SELECT coalesce(period_length_basis,'-'), count(*) FROM fact_version GROUP BY 1").fetchall())
    stats["currency"] = dict(con.execute("SELECT coalesce(currency,'NULL'), count(*) FROM fact_version GROUP BY 1").fetchall())
    stats["holding_known_basis"] = dict(con.execute("SELECT coalesce(holding_known_basis,'-'), count(*) FROM entity WHERE holding_from_period IS NOT NULL GROUP BY 1").fetchall())
    stats["holding_verification_status"] = dict(con.execute("SELECT coalesce(holding_verification_status,'-'), count(*) FROM entity WHERE holding_from_period IS NOT NULL GROUP BY 1").fetchall())
    stats["grade_expost_differs"] = dict(con.execute("SELECT grade || '->' || grade_expost, count(*) FROM fact_version WHERE grade IS DISTINCT FROM grade_expost GROUP BY 1").fetchall())
    stats["security_link"] = dict(con.execute("SELECT evidence_type, count(*) FROM security_link GROUP BY 1").fetchall())
    stats["security_link_rejected"] = dict(con.execute("SELECT reason, count(*) FROM security_link_rejected GROUP BY 1").fetchall())
    stats["link_evidence_mode"] = link_mode
    stats["entity_corp_code_conflicts"] = con.execute("SELECT count(*) FROM entity WHERE corp_code_conflict").fetchone()[0]
    con.close()
    print(json.dumps(stats, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
