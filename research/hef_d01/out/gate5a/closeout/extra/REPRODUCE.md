# HEF-D01-G5A-CLOSEOUT-002 독립 재현 명령

DART 호출 없음. 키·토큰 불필요. 입력은 아래 동결 해시(`run/freeze_inputs.json`)와 같은 파일이어야 한다.

## 0. 코드와 입력

```
git clone https://github.com/jsw1208j-alt/INDUSTRY-MAP.git && cd INDUSTRY-MAP
git checkout research/hef-d01-g5a-fix2        # 재생성 실행 커밋 a34574f, 후처리 실행 커밋 700d5e6 (그 뒤 변경은 out/ 아래뿐)
cd research/hef_d01
pip install --break-system-packages -r requirements_pinned.txt
```

| 이름 | 내용 | 파일 수 | 트리 SHA-256 (`freeze.py` 기준) |
|---|---|---|---|
| L1 | 일괄다운로드 파싱본 (values/rows/quarantine) | 324 | c2264e16c51d2175c80e663201c57486256f93992c3df861a0dc056ed7849148 |
| M1 | research/m1/out (fshist·공시 목록·XBRL 복원) | 585 | 71a4ac2f212c45cb4f76881e4c42174b66b47e54cc7c9a48edb9c12fcad546e0 |
| G3 | Gate 3 산출물 (corp_code_links 등) | 10 | 13863f2272afe70c7f503a11d8426be1243e818cb916af1966c9013db4bafa88 |
| G4 | Gate 4 산출물 (identity_grades 등) | 15 | 71fd73349565e8da3de3495ce50b6865fde95af42e3a4c320912331a2412a6b2 |
| FV | hef-t01 fin_versions.json | 1 | 2280c2f5d3af802ae58d16e458b38b677203acb2111166e1b51e9d104481604e |
| KRX_IN | KIND new_listing·listed·delisted.xls | 3 | 6d5564f68807fa2ba29f81e52bbbf54fb32aedffeb1d5287fb6f3c64ddf76930 |

후처리 추가 입력(`post/freeze_post_inputs.json`): M1 연구소 코드(m1_code 5,085파일), corpCode 파일, pilot100 매니페스트, 수정 전 저장소(old_store = r8 store.duckdb).

## 1. 회귀 시험

```
python -W ignore -m unittest discover -s . -p "test_*.py"      # 187건 OK (extra/regression_187.txt)
```

## 2. 재생성 (깨끗한 트리 강제)

```
REQUIRE_CLEAN=1 bash regen_g5a.sh RUN L1 M1 G3 G4 FV KRX_IN
# 확인: RUN/freeze_verify.log 첫 줄 MATCH, RUN/output_verify.log 첫 줄 MATCH, RUN/hash_compare.json identical=true
# 논리 해시(RUN/run_manifest.json logical_hash)가 run/run_manifest.json 과 같아야 한다
```

## 3. 후처리 (누수 검사 + 원천 절단 재생성 + 전후 변화량 + M1 행렬)

```
bash post_regen_tools.sh RUN M1 M1_CODE CORPCODE PILOT WORK G3 G4 FV OLD_STORE
# OLD_STORE = 수정 전 코드로 만든 저장소(r8). 없으면 delta 를 건너뛴다.
# 확인: post_manifest.json leak_check_exit_code=0, final_sample_leak_check.json total_leaks=0·controls_undetected=[],
#       e2e_prefix_invariance.total_diff_rows=0
```

## 4. 수정 전 코드 반례 기준선 (선택)

```
git worktree add OLD b0cbf9f
python -W ignore prefix_invariance.py --code OLD/research/hef_d01 --full OLD_STORE --work W --out base.json \
  --l2 RUN_OLD/l2_a --m1 M1 --g3 G3 --g4 G4 --fv FV --hold RUN_OLD/holding_firms.csv --guards RUN_OLD/guards --krx RUN_OLD/krx \
  2017-06-30 2020-12-31 2023-12-31 2026-12-07
# 기대: 종료 코드 3, diff_rows 2017-06-30 4,454 / 2020-12-31 12,002 / 2023-12-31 0 / 2026-12-07 0 (extra/prefix_baseline_b0cbf9f.json)
```

## 5. 커밋·산출물 일치 증명

```
python evidence_check.py RUN --published out/gate5a/closeout/run:.:run --published out/gate5a/closeout/guards:guards:*.csv \
  --published out/gate5a/closeout/post:post:post --post RUN/post/post_manifest.json
# 9개 항목 모두 OK (extra/evidence_check_success.txt)
```
