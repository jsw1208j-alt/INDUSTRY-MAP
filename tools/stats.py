"""성적표에 쓰는 작은 통계 도구 (표준 라이브러리만).

  mean_ci(xs)        평균과 95% 신뢰구간 (표본이 작으면 t 분포 값)
  wilson(k, n)       맞힌 비율의 95% 구간 (윌슨 구간: 표본이 작거나 비율이 0·1에 가까워도 무너지지 않는다)
  diff_ci(a, b)      두 묶음 평균 차이와 95% 구간 (웰치 방식: 두 묶음의 퍼짐이 달라도 된다)
  verdict(...)       '표본 부족' / '플러스' / '마이너스' / '구별 안 됨'
  summary(xs, ...)   위를 한 번에: {n, mean, ci, hit, hit_ci, verdict}

화면에는 판정과 함께 n·구간을 같이 보인다. 구간이 0을 걸치면 '구별 안 됨'이다 — 우연과 가려낼 수 없다는 뜻이지
'틀렸다'는 뜻이 아니다.
"""
import math

# 양쪽 95% t 값 (자유도 1~30). 그 위는 1.96 에 가깝다
_T = [12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201, 2.179, 2.160, 2.145, 2.131,
      2.120, 2.110, 2.101, 2.093, 2.086, 2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048, 2.045, 2.042]


def tval(df):
    if df < 1:
        return float("inf")
    return _T[df - 1] if df <= 30 else 1.96 + 2.4 / df


def mean_ci(xs):
    n = len(xs)
    if n == 0:
        return None, None, None
    m = sum(xs) / n
    if n < 2:
        return m, None, None
    sd = math.sqrt(sum((x - m) ** 2 for x in xs) / (n - 1))
    h = tval(n - 1) * sd / math.sqrt(n)
    return m, m - h, m + h


def wilson(k, n, z=1.96):
    if n == 0:
        return None, None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


def diff_ci(a, b):
    """평균(a) − 평균(b) 와 95% 구간"""
    if len(a) < 2 or len(b) < 2:
        return None, None, None
    ma, mb = sum(a) / len(a), sum(b) / len(b)
    va = sum((x - ma) ** 2 for x in a) / (len(a) - 1)
    vb = sum((x - mb) ** 2 for x in b) / (len(b) - 1)
    se2 = va / len(a) + vb / len(b)
    if se2 == 0:
        return ma - mb, ma - mb, ma - mb
    df = se2 ** 2 / ((va / len(a)) ** 2 / (len(a) - 1) + (vb / len(b)) ** 2 / (len(b) - 1))
    h = tval(int(df)) * math.sqrt(se2)
    return ma - mb, ma - mb - h, ma - mb + h


def verdict(n, lo, hi, min_n):
    if n < min_n or lo is None:
        return "표본 부족"
    if lo > 0:
        return "플러스"
    if hi < 0:
        return "마이너스"
    return "구별 안 됨"


def r(x, k=2):
    return None if x is None else round(x, k)


def summary(xs, min_n=30):
    m, lo, hi = mean_ci(xs)
    k = sum(1 for x in xs if x > 0)
    wl, wh = wilson(k, len(xs))
    return {"n": len(xs), "mean": r(m), "ci": [r(lo), r(hi)] if lo is not None else None,
            "hit": r(k / len(xs) * 100, 1) if xs else None,
            "hit_ci": [r(wl * 100, 1), r(wh * 100, 1)] if wl is not None else None,
            "verdict": verdict(len(xs), lo, hi, min_n)}


def rate_vs_base(k, n, base, min_n=30):
    """맞힌 비율이 기준율(아무거나 골랐을 때 맞을 확률)보다 높은가. base 는 0~1"""
    wl, wh = wilson(k, n)
    if n < min_n or wl is None or base is None:
        v = "표본 부족"
    elif wl > base:
        v = "기준보다 높음"
    elif wh < base:
        v = "기준보다 낮음"
    else:
        v = "기준과 구별 안 됨"
    return {"k": k, "n": n, "rate": r(k / n * 100, 1) if n else None,
            "ci": [r(wl * 100, 1), r(wh * 100, 1)] if wl is not None else None,
            "base": r(base * 100, 1) if base is not None else None, "verdict": v}
