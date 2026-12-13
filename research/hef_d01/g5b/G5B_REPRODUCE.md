# Gate 5-B 재현 절차

1. 브랜치 `research/hef-d01-g5b-collection` 을 받는다.
2. 모집단(호출 0회):
   ```
   python -I research/hef_d01/g5b/universe.py research/hef_d01/out <company_info.json> research/hef_d01/out/gate5b_collection
   ```
   `company_info.json` 은 `research/m1-data` 브랜치의 `research/m1/out/company_info.json`.
   결과 `G5B_TARGET_UNIVERSE.csv` 는 커밋된 파일과 바이트 단위로 같아야 한다.
3. 오프라인 시험: `python -m pytest -q research/hef_d01/g5b/test_g5b_collect.py`
4. 수집 실행: `research/hef_d01/g5b/requests/current.json` 을 고쳐 push 하면 `.github/workflows/g5b-collect.yml` 이 돈다.
   키는 저장소 비밀값 `DART_API_KEY`. 로컬에서 돌릴 때는 환경변수로만 넣는다(파일·명령행 인자 금지).
5. 재개: 같은 요청을 다시 push. 원장(`G5B_COLLECTION_LEDGER.csv`)에 OK/NO_DATA 로 남은 작업은 다시 부르지 않는다.
   체크포인트 `G5B_CHECKPOINT.json` 하나로 어디까지 됐는지 알 수 있다.
6. 무결성 전수 점검: 복원 안내서(`G5B_RESTORE_GUIDE_KO.md`)대로 Release 묶음을 받은 뒤
   `python -I research/hef_d01/g5b/verify.py --ledger-dir research/hef_d01/out/gate5b_collection --full-restore <폴더>`

주의: DART 응답은 조회 시점의 상태다. 같은 날 다시 받아도 그 사이 새 공시·정정이 있으면 내용이 달라질 수 있다.
그래서 재수집 결과는 기존 파일을 덮어쓰지 않고 새 판(`.v_<해시>`)으로 남는다.
