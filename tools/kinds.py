"""사실의 종류(kind) — 무엇에 관한 사실인가.

팩트 요약을 쓸 때 Claude 가 `kind` 를 붙이고(digest.py 가 형식을 검사한다), 붙이지 않았거나 예전 사실이면
여기 규칙으로 짐작한다. '한다리에게 묻기'가 "요즘 파업 난 회사", "삼성 최근 수주" 같은 질문을 이것으로 찾는다.

    python tools/kinds.py            # data/digest.json · digest_month.json 에서 kind 가 없는 사실을 채운다 (있는 것은 그대로)
    python tools/kinds.py --dry      # 바꾸지 않고 종류별 개수만 본다
"""
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# 종류 id → 화면 이름
KINDS = {
    "order": "수주·공급계약",
    "earn": "실적",
    "invest": "투자·증설",
    "deal": "인수·합병·지분",
    "partner": "협력·제휴",
    "labor": "노사·파업",
    "legal": "소송·제재·조사",
    "people": "인사·경영진",
    "policy": "정책·규제",
    "product": "제품·기술·임상",
    "return": "배당·자사주",
    "fund": "자금·상장",
    "accident": "사고·유출",
    "view": "전망·증권사 의견",
    "market": "가격·판매·시장",
}

# 위에서부터 먼저 맞는 것. 문장 앞쪽(주어와 동사)이 더 중요하므로 첫 문장을 먼저 본다.
RULES = [
    ("view", r"목표주가|목표가|투자의견"),
    ("accident", r"화재가|화재로|불이 나|폭발|사고가|사고로|유출|해킹|리콜|정전|붕괴|누출|손상|전력이 .*끊겨"),
    ("labor", r"파업|노조|노사|단식|임금 ?교섭|쟁의|희망퇴직|구조조정"),
    ("legal", r"소송|판결|1심|2심|항소|상고|과징금|제재|검찰|송치|기소|압수수색|공정위|무효(로|라|를|가|소송|확인)|가처분|특허 ?분쟁|벌금|감리|청문회|블랙리스트|조사에|조사를|브리핑을 요청"),
    ("people", r"사장|승진|선임|연임|사임|물러났|퇴진|별세|인사(를)? 단행|CEO|CFO|거취|후임|영입|데려왔|대표로"),
    ("return", r"배당|자사주|주주환원|소각|주주우대"),
    ("fund", r"상장(을|에|예비|돼)|IPO|유상증자|회사채|조달|대출|차입|신주|전환사채|공모|예비심사|투자 ?유치|원을 마련|회생절차"),
    ("order", r"수주|공급 ?계약|납품|계약을 (맺|체결)|계약을 늘려|따냈|따내|우선협상|발주|공급한다|공급하기로|공급했|주문했|구매 ?계약|입찰|시공사"),
    ("deal", r"인수|합병|매각|넘겼|넘겨받|지분|M&A|분할|흡수|주식교환|양수"),
    ("partner", r"협력|협약|손잡|제휴|MOU|양해각서|파트너|함께 만든|함께 한다|회원으로"),
    ("earn", r"분기|실적|매출|영업이익|순이익|영업손실|순손실|흑자|적자|이익률"),
    ("market", r"코스피|코스닥|지수|급락|폭락|순매도|상한가"),
    ("invest", r"증설|투자|착공|준공|공장|라인|생산능력|설비|짓는다|짓기로|짓고|짓는 공사|신설|늘린다|건설한다|확보했|매장"),
    ("product", r"출시|개발|임상|승인|허가|양산|공개|선보|특허|기술|신약|모델|플랫폼|혁신상|인증|취항|데뷔|제품|연구|등급을 받"),
    ("policy", r"정부|장관|국회|법안|관세|규제|보조금|대통령|위원회|당국|부처|지원책|수출 ?통제|금리|연준|FOMC|정상회담|공고|중앙계약|선거|합의"),
    ("view", r"전망|증권|리포트|보고서|예상|추정|평가했|봤다|진단|지적|경고|보도가 나왔"),
    ("market", r"가격|값|수출|수입|물가|판매|점유율|재고|운임|환율|유가|통항|구매액|관광객|분양가|차트|수수료|경쟁"),
]
NOISE = re.compile(r"투자증권|투자자|투자은행|자산운용|삼성화재|현대해상화재")
RX = [(k, re.compile(p)) for k, p in RULES]


def guess(text):
    t = NOISE.sub("", text or "")
    first = re.split(r"(?<=다)\.\s", t, maxsplit=1)[0]
    for part in (first, t):
        for k, rx in RX:
            if rx.search(part):
                return k
    return ""


def fill(doc, force=False):
    n = Counter()
    for facts in (doc.get("chains") or {}).values():
        for f in facts:
            if f.get("kind") in KINDS and not force:
                n[f["kind"]] += 1
                continue
            k = guess(f.get("text"))
            if k:
                f["kind"] = k
            else:
                f.pop("kind", None)
            n[k or "-"] += 1
    return n


def main(argv):
    dry = "--dry" in argv
    total = Counter()
    for name in ("data/digest.json", "data/digest_month.json"):
        p = ROOT / name
        if not p.exists():
            continue
        doc = json.loads(p.read_text(encoding="utf-8"))
        total += fill(doc)
        if not dry:
            p.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("사실 종류:", ", ".join(f"{KINDS.get(k, '모름')} {v}" for k, v in total.most_common()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
