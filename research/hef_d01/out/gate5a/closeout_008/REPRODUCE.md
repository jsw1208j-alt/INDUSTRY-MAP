# CLOSEOUT-008 재현 절차 (`REPRODUCE.md`)

- 지시서: HEF-D01-G5A-CLOSEOUT-004 (이어받기, 2026-12-13)
- 브랜치: `research/g5a-closeout-008-reverify-20261213` (기준 `90362b3`, 007-final B1 감사 커밋)
- 환경: Python 3.13.18, duckdb 2.0.1, polars 2.2.0, pyarrow 26.0.1 (pip 설치). DART API 호출 0건, 유료 API 0건.
- 기존 브랜치·원본은 수정하지 않았다. 코드 변경 없음(새 시험 파일 `test_closeout_008.py`, 검증 스크립트 `verify_frozen_inputs_008.py`만 추가).

## 0. 입력 확보 (모두 기존 보존 자료)
- 원시 DART 일괄 ZIP 176개: GitHub Release `dart-bulk-raw-v1.0` (중복 `.1.zip`, 범위 밖 `2026_1Q_20261204015637.zip` 제외)
- M1: 브랜치 `research/m1-data` 의 `research/m1/out` (git archive)
- FV: 브랜치 `hef-t01/reopen-pit` 의 `data/pit/fin_versions.json`
- G3·G4·KRX 파생표: 이 브랜치의 `out/gate3`, `out/gate4`, `out/gate5a/krx`
- KRX 원본 xls 3개, G3 `run.out`, G4 `metrics.out`: 드라이브 동결 ZIP 안에만 있음 → 이 환경에서는 미확보 (OPEN_ISSUES C008-04)

## 1. 동결 입력 대조
```bash
python3 verify_frozen_inputs_008.py out/gate5a/closeout/run/freeze_inputs.json out/gate5a/closeout_008/frozen_input_verification.json \
  l1=L1_FRESH m1=M1 fv=FV_DIR g3=out/gate3 g4=out/gate4 krx_in=KRX_IN --raw RAW_DIR out/HEF-D01_SOURCE_MANIFEST.csv
```

## 2. L1 새로 파싱
```bash
POLARS_MAX_THREADS=3 python3 -W ignore run_parse.py RAW_DIR L1_FRESH $(cd RAW_DIR && ls 20??_?Q_{BS,PL,CF,CE}_*.zip | grep -v '\.1\.zip$')
```

## 3. 이중 재생성 (각 실행 안에서 L2 를 다시 두 번 만들어 논리 해시 비교)
```bash
for r in a b; do bash regen_g5a.sh RUNS/run_$r L1_FRESH M1 out/gate3 out/gate4 FV/fin_versions.json; done
```

## 4. KRX 포함 저장소 두 벌 + 정확 비교
```bash
for r in a b; do python3 -W ignore build_store.py RUNS/store_$r.duckdb RUNS/run_$r/l2_a M1 out/gate3 out/gate4 FV/fin_versions.json \
  RUNS/run_$r/holding_firms.csv RUNS/run_$r/guards out/gate5a/krx; done
python3 -W ignore verify_store_reproducibility.py RUNS/store_a.duckdb RUNS/store_b.duckdb --out out/gate5a/closeout_008/store_reproducibility_a_vs_b.json \
  --state-dir STATE --l2-a RUNS/run_a/l2_a --l2-b RUNS/run_b/l2_a --memory-limit 3GB --threads 3
```

## 5. 누출 검사·접두 불변성
```bash
python3 -W ignore final_sample_leak_check.py RUNS/store_a.duckdb out/gate5a/closeout_008/leak_check_2026-12-07.json 2026-12-07
python3 -W ignore final_sample_leak_check.py RUNS/store_a.duckdb out/gate5a/closeout_008/leak_check_new_dates.json 2018-04-02 2019-05-16 2021-03-31 2022-11-15 2025-08-15
for dt in 2016-06-01 2017-06-30 2020-12-31 2023-12-31 2018-04-02 2019-05-16 2022-11-15 2025-08-15; do
  python3 -W ignore prefix_invariance.py --code . --full RUNS/store_a.duckdb --work WORK --out out/gate5a/closeout_008/e2e_prefix_$dt.json \
    --l2 RUNS/run_a/l2_a --m1 M1 --g3 out/gate3 --g4 out/gate4 --fv FV/fin_versions.json --hold RUNS/run_a/holding_firms.csv \
    --guards RUNS/run_a/guards --krx out/gate5a/krx $dt
done
```

## 6. 회귀 시험
```bash
python3 -W ignore -m unittest discover -s research/hef_d01 -p 'test_*.py'
```
기존 214개 통과. 새 반례 시험 `test_closeout_008.py::test_C008_01` 은 결함을 재현하므로 **실패가 정상 증거**다(215개 중 1개 실패).

## 7. 매니페스트
```bash
sha256sum -c research/hef_d01/out/gate5a/closeout_008/MANIFEST.sha256
```
