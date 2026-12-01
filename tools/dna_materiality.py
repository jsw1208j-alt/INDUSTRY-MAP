"""Research valuation materiality policy, all amounts integer KRW.
Compares already identified like-for-like amounts; never proves semantic identity.
No rounding of stored source amounts or tolerance for missing inputs.
"""
POLICY = "materiality_krw_100k_rel_1bp_v1"

def limit(reference):
    if type(reference) is not int:
        raise ValueError("integer KRW reference required")
    return min(100000, abs(reference)//10000)

def within(observed, reference):
    return (type(observed) is int and type(reference) is int
            and abs(observed-reference)<=limit(reference))

def comparison(observed,reference):
    return {"observed_won":observed,"reference_won":reference,
            "difference_won":observed-reference,"limit_won":limit(reference),
            "passed":within(observed,reference)}
