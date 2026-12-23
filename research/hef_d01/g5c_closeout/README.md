# HANDARI M0 Gate 5-C 판본 규칙 통일본 (2026-12-23)

연구용이다. `approval: false`. 운영, Gate 6, M1 승인이 아니다.

## 무엇이 들어 있나
- `replay_versions.py`: R6 판본 규칙. R6 묶음과 바이트가 같고, 실행할 때 해시를 확인한다.
- `canonical.py`: 판정의 유일한 입구. R3·R4·R6 실행기가 모두 여기 결과만 쓴다.
- `EFFECT_REGISTRY.json`, `registry.py`: 정정 효과의 근거. 변경 항목과 금액은 공시문 근거로 적고 XBRL은 대조에만 쓴다.
- `completeness.py`: DART 비고 '정'을 이용한 목록 완전성 검사. 언제나 보류 방향으로만 작동한다.
- `pipeline.py`, `g5c/run_stage3.py`, `g5c/run_native_r4.py`, `run_r6.py`: R3 → R4 → R6 실행. 마지막에 두 결정표의 상태와 접수번호가 모두 같은지 확인한다.
- `census.py`: 동결 색인 59,609개 보고서군 전체에서 옛 규칙과 새 규칙을 다시 센다.
- `g5c/replay.py`의 `select_version`, `g5c/boundaries.py`의 `gate`: 옛 결과 비교용으로만 남겼다.

## 다시 실행
Python 3.12 이상, DuckDB 1.4.4, Polars 1.36.1, PyArrow 22.0.0, NumPy 2.3.5.

```bash
bash rerun.sh 라이브러리_폴더
```

공개 동결 원장과 Release `g5b-raw-v1` 묶음 8개(약 103MB)를 받아 해시를 확인한 뒤 시험과 집계를 돌리고, 보관한 결과와 바이트까지 같은지 본다. DART·KRX 원문까지 다시 확인하려면 두 사이트에 접속되는 곳에서 `--primary`를 붙인다.

`independent/`는 이전 묶음에서 가져온 별도 검산 코드다. 같은 작성 흐름에서 나온 자기 검산이라 외부 독립 감사로 세지 않는다.
