# HEF-D01 — DART 일괄다운로드 파서·검증 (연구 브랜치, main 병합 금지)

v0.2.0 (연구소 감사 HEF-D01-G3-AUTH-001 결함 F01~F07 반영)
- 원본: Release `dart-bulk-raw-v1.0` (매니페스트 `out/HEF-D01_SOURCE_MANIFEST.csv`)
- `parse_bulk.py`: L1 rows(원본 줄 전체)·values(Int64, 줄·열 위치·헤더 원문·역할)·quarantine. 헤더 등록표 밖의 스키마는 격리
- `run_parse.py`: 체크포인트 키 (sha256, 파서, 스키마), 출력 해시 재확인 후에만 건너뜀, 원자적 저장
- `verify_g2.py OUT_DIR M1_DIR`: fshist 대조·정정 판별·회계식·기업 수 재현 → `out/verify/`
- 시험: `python -m unittest test_parse_bulk` (17개)
- 결함 장부: `out/HEF-D01_DEFECT_LEDGER.csv`
- 대용량 Parquet는 저장소에 넣지 않음. DART 호출 0, Actions 0.
