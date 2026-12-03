# HEF-T01 PIT-LISTING-UNIVERSE — 생존 편향 측정 (2026-12-04)

재현:
1. `research/t02/job.json`에 작업을 순서대로 넣어 push한다: `delist` → `delist2`(시간 한도에 걸리면 같은 job으로 다시 push, 이어받음) → `delist_why` → `delist_band` → `us_band`.
2. 그다음 아래 명령을 실행한다.
```
python tools/t02/listing_universe_analyze.py research/t02/out > research/t02/out/listing_universe_final.json
```

원천: DART OpenAPI(`list.json` 거래소공시, `company.json`, `corpCode.xml`, `fnlttSinglAcnt.json`), SEC(EDGAR full-index `form.idx`, `submissions`, `frames dei:EntityPublicFloat`, `company_tickers.json`). 공시 원문은 받지 않았다. KIND 화면은 쓰지 않았다.

확인된 원천 특성:
- DART `list.json`의 `corp_cls`는 **지금** 값이다. 그래서 이미 퇴출된 회사는 'E'로 나온다.
- DART `pblntf_detail_ty`는 무시된다. 거래소공시 전체가 온다.
- '상장폐지결정' 공시는 자진상폐에도 나온다. 부실 판정에 쓸 수 없다.
- SEC Form 25-NSE는 채권·우선주 상장폐지에도 나온다. 실제 퇴출로 보려면 Form 15가 있어야 한다.
- frames public float에는 1,000배 단위 오류가 있다(ODP, CapStar, Inozyme 등).

결과 (회원사 규모 하위 10% 이상 · 회원사 업종):

| | 퇴출 / 모집단 | 3.4년 | 연 | 사유 |
|---|---|---|---|---|
| 한국 | 44 / 1,447 | 3.0% | 0.9% | 인수합병·자진 30, 부실 9, 혼재 5 |
| 미국 | 14 / 472 | 3.0% | 0.9% | 모두 인수합병 |

- 모든 규모 기준으로 보면 한국은 3,006곳 중 268곳이 퇴출했다(8.9%).
- 20일 스프레드 영향은 추정 상한 ±0.06%p다. 가정은 PR #39에 적었다.
- 퇴출사 명단은 `listing_universe_final.json`의 `exits_list`에 있다.
