"""Receipt-specific reviewed PPE rollforward evidence. No amount substitution."""
_REVIEWED = {
    ("20261116000562", "current"): (655519467000, "현대글로비스"),
    ("20261116000562", "prior"): (552071820000, "현대글로비스"),
    ("20260318001205", "current"): (754535530000, "현대글로비스"),
    ("20261116001531", "current"): (48099576000, "신흥에스이씨"),
    ("20261116001531", "prior"): (49760486000, "신흥에스이씨"),
    ("20260318001581", "current"): (65185654000, "신흥에스이씨"),
    ("20260706000279", "current"): (65185654000, "신흥에스이씨"),
    ("20261113000584", "current"): (34517603000, "대한전선"),
    ("20261113000584", "prior"): (27125233000, "대한전선"),
}

def reviewed_proof(receipt, scope, period, dep):
    if scope != "CFS" or type(dep) is not int:
        return None
    match = _REVIEWED.get((receipt, period))
    if not match or match[0] != dep:
        return None
    return {"receipt":receipt,"scope":scope,"period":period,"dep_won":dep,
            "issuer":match[1],"method":"reviewed_ppe_rollforward_rou_included",
            "source":"https://dart.fss.or.kr/dsaf001/main.do?rcpNo="+receipt}
