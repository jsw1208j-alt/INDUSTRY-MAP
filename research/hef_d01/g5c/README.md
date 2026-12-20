# 5-C 공시 원천 재현

수집 코드는 별도 5-B 브랜치에 있습니다. 이 디렉터리는 이미 보존된 묶음과 동결된 5-B 원장 사본을 읽습니다. 결과의 `approval=false`를 유지합니다.

```bash
python -m unittest g5c.test_replay g5c.test_f02_check
python g5c/replay.py "$LEDGER_DIR" "$BUNDLE_DIR" --corp 00299002 --period 2014.12 --as-of 2015-05-16
python g5c/snapshot.py "$LEDGER_DIR" "$TARGET_CSV" "$RELEASE_JSON" "$BUNDLE_DIR" "$LOCAL_GAPS_CSV"
```

`research/hef_d01`에서 실행합니다. `RELEASE_JSON`은 `gh release view g5b-raw-v1 --json assets`의 결과입니다. 원장과 대상 CSV는 같은 Git SHA에서 읽습니다. 최초 스냅숏은 [e210bb8c7e3893a461b6f20008557d70e5ca2479](https://github.com/jsw1208j-alt/INDUSTRY-MAP/commit/e210bb8c7e3893a461b6f20008557d70e5ca2479)입니다. 보고서에는 표본 원천과 해시만 기록합니다. 수신한 원본 바이트와 미확보 접수번호 CSV는 로컬 자료로 다룹니다.

- [first_filing.json](first_filing.json)의 첫 사례는 법인 `00299002`의 2014.12 사업보고서입니다. 날짜 단위로 알려진 공시는 다음 한국 날짜부터 선택됩니다. 두 판의 DART 목록, 묶음, XBRL ZIP을 검증했습니다.
- `SOURCE_UNAVAILABLE`이면 같은 기간의 다른 판으로 자동 대체하지 않습니다. 같은 날 여러 판이 있거나 첨부 정정의 재무 영향이 불명확하면 보류합니다. M0의 같은 날 최종 접수번호 규칙을 정본에 연결하기 전에는 순서와 영향에 관한 근거가 필요합니다.
- `snapshot.py`는 대상 모집단, 바이트 수와 해시, 묶음 내 누락, NO_DATA 재확인, 대체 판본을 대조합니다. 종료 코드 2는 수집·재확인 또는 복원 미완료입니다. 코드 1은 범위나 무결성에 불일치가 있음을 뜻합니다.
- 다음 입력 계약은 법인·보고 기간·연결/별도·계정·통화·단위·접수번호·원천 해시를 각각 기록해야 합니다. XBRL의 `contextRef`, `unitRef`, `decimals`를 연결하고, 결산 통화와 배율의 근거가 없으면 수치를 보류합니다. 공시일과 실제 수집 시각을 구분합니다. 이번 재현은 원본 읽기와 판본 선택까지입니다.
- `f02_check.py`는 HIVE 시간 경계의 독립 검산에 씁니다. 공표·공개 가용과 수집·검증 시각의 경계를 확인합니다. 권리·등급의 이력 판정과 승인은 이 입력 계약에서 별도 근거가 필요합니다.
