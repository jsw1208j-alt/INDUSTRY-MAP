# HEF-D01 Gate 5-B 원천 수집 (research/hef-d01-g5b-collection)

Gate 5-A 는 HOLD 그대로다. 이 브랜치는 5-A 코드·산출물을 바꾸지 않고, 원천 보존 계층(`out/gate5b_collection/`)에만 쓴다.
main 병합·제품 반영·M1~M4 연결 금지.

| 파일 | 역할 |
|---|---|
| `universe.py` | 모집단 확정(호출 0). 식별자는 DART 고유번호 |
| `collect.py` | OpenDART 원천 수집(list / doc / xbrl). 원문 바이트 저장, sha256, 원장, 재개, 중복 방지 |
| `persist.py` | 배치 묶음을 GitHub Release `g5b-raw-v1` 에 올리고 다시 내려받아 해시 대조한 뒤에만 매니페스트에 기록 |
| `verify.py` | 무결성·처리 상태 점검, 미확보 원장 |
| `run_request.sh` | Actions 에서 요청 파일 1개를 배치로 실행, 배치마다 커밋 |
| `requests/current.json` | 실행 요청. 이 파일을 바꿔 push 하면 `.github/workflows/g5b-collect.yml` 이 돈다 |
| `test_g5b_collect.py` | 오프라인 시험(재개, 중복 방지, 오류 복구, 키 비노출, 덮어쓰기 방지, 복원) |

키: 저장소 비밀값 `DART_API_KEY` 를 Actions 환경변수로만 받는다. 파일·로그·원장에 쓰지 않는다.
재개: 체크포인트 `out/gate5b_collection/G5B_CHECKPOINT.json` 과 원장만 보면 된다. 같은 요청을 다시 push 하면 끝난 작업은 건너뛴다.
