# research/t02-pit — HEF-T02 연구 브랜치

CEO 승인(2026-12-02): ② 가격 기준 확인용 외부 호출(10회 이하) ④ DART 원본 XBRL 표본 150회.
제품 코드·main·운영 데이터는 건드리지 않는다. `research/t02/job.json` 을 바꿔 push 하면 `.github/workflows/t02-pit.yml` 이 돈다.

| 작업 | 결과 파일 |
|---|---|
| price_basis | out/price_basis.json — 네이버 차트(국내 fchart·해외 api.stock.naver.com)가 분할 수정주가인지 |
| xbrl_sample | out/xbrl_sample.json — 원본 확보율·파싱 가능률·종류별 집계 (원본 zip 은 아티팩트) |
