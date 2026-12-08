"""법인 동일성 미확정(IDENTITY_OPEN) 판정 — 단일 정의. exclusion_ledger.py 와 build_store.py 가 같이 쓴다.
기존 PROVISIONAL 이면서 KRX 상장 연속(KRX_CONTINUITY_SUPPORTED) 또는 폐지 정합(KRX_DELISTED_CONSISTENT)이면 '근거 보강'(등급 승격 아님).
그 밖의 KRX 검토 대상(기존 UNRESOLVED·CONFLICT 또는 KRX 이상 신호)은 IDENTITY_OPEN — 엄격 표본에서 뺀다.
"""
SUPPORTED_CLASSES = ("KRX_CONTINUITY_SUPPORTED", "KRX_DELISTED_CONSISTENT")


def is_supported(row) -> bool:
    return row["grade"] == "PROVISIONAL" and row["krx_proposed_grade"] in SUPPORTED_CLASSES


def split(rows):
    sup = [r for r in rows if is_supported(r)]
    opn = [r for r in rows if not is_supported(r)]
    return sup, opn
