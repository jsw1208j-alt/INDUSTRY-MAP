# HEF-D01 Gate 2 — DART 일괄다운로드 표본 파서·검증 (연구 브랜치, main 병합 금지)

- 원본: Release `dart-bulk-raw-v1.0` (178 자산, 매니페스트 `out/HEF-D01_SOURCE_MANIFEST.csv`)
- 파서: `parse_bulk.py` (L1 값 단위 long 형식, 원본 문자열 보존, 결측≠0), 실행기 `run_parse.py` (파일 단위 체크포인트 `out/checkpoint_ledger.jsonl`, 같은 sha·파서 버전은 건너뜀)
- 시험: `python -m unittest test_parse_bulk`
- 대조 결과: `out/HEF-D01_FSHIST_RECON_SUMMARY.csv`, `out/HEF-D01_RESTORE_CASE_CHECK.csv`
- `sample_l1_2022_4Q_PL.parquet`: 바이너리 push 시험용 표본 1개. 전체 L1 Parquet는 저장소에 넣지 않음.
- DART 호출 0, Actions 0.
