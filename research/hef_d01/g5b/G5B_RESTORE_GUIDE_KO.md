# Gate 5-B 영구 저장소 복원 안내서

- 원문 위치: GitHub 저장소 `jsw1208j-alt/INDUSTRY-MAP` 의 Release `g5b-raw-v1` (사전 공개판 표시, 비공개 저장소라 외부 공개 아님).
- 묶음 목록과 해시: `research/hef_d01/out/gate5b_collection/G5B_ASSET_MANIFEST.csv`
- 파일별 해시: `G5B_SOURCE_MANIFEST.csv` (raw_path, sha256, 어느 묶음에 있는지)

## 복원
```
mkdir g5b_restore && cd g5b_restore
# 묶음 하나씩 (REST API, 자산 id 는 releases/tags/g5b-raw-v1 응답의 assets[].id)
gh api repos/jsw1208j-alt/INDUSTRY-MAP/releases/tags/g5b-raw-v1 --jq '.assets[]|"\(.id) \(.name)"' |
while read id name; do gh api repos/jsw1208j-alt/INDUSTRY-MAP/releases/assets/$id -H "Accept: application/octet-stream" > "$name"; done
cd .. && python -I research/hef_d01/g5b/verify.py --ledger-dir research/hef_d01/out/gate5b_collection --full-restore g5b_restore
```
`full_restore_check.n_problems` 가 0 이어야 한다. 묶음 해시가 틀리면 그 묶음은 쓰지 않는다.

## 원문 구조
- `list/<corp_code>/pNNN.json`: OpenDART list.json 응답 그대로(정기공시 A, 2015-01-01~조회일, last_reprt_at=N → 최초·정정 판본 모두).
  응답의 stock_code·corp_name 은 조회 시점 값이다. 과거 시점 식별에 쓰지 않는다.
- `doc/<접수번호 앞 6자리>/<rcept_no>.zip`: document.xml 원문 ZIP 그대로.
- `xbrl/<접수번호 앞 6자리>/<rcept_no>.zip`: fnlttXbrl.xml 원본 XBRL ZIP 그대로.
