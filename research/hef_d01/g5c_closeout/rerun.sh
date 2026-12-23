#!/usr/bin/env bash
# 사용: bash rerun.sh [라이브러리 폴더]. DuckDB 1.4.4, Polars 1.36.1, PyArrow 22.0.0, NumPy 2.3.5 가 필요하다.
# DART·KRX 원문은 --primary 를 붙이고 접속이 될 때만 다시 확인한다. 기본 실행은 확인하지 않았다고 결과에 적는다.
set -euo pipefail
cd "$(dirname "$0")"
primary=0; deps=''
for a in "$@"; do if [ "$a" = --primary ]; then primary=1; else deps="$a"; fi; done
sha256sum --quiet -c SHA256SUMS.txt
export PYTHONPATH="$PWD:$PWD/upstream${deps:+:$deps}" PYTHONDONTWRITEBYTECODE=1
base=https://raw.githubusercontent.com/jsw1208j-alt/INDUSTRY-MAP/70a5a31f121b3966c601db8334b0c79db0a25156/research/hef_d01/out/gate5b_collection
mkdir -p bundles
for f in G5B_ASSET_MANIFEST.csv G5B_COLLECTION_LEDGER.csv G5B_RECEIPT_INDEX.csv.gz G5B_SOURCE_MANIFEST.csv; do test -f "$f" || curl -fsSL "$base/$f" -o "$f"; done
xargs -P 8 -I{} sh -c 'test -f "bundles/{}" || curl -fsSL --retry 3 "https://github.com/jsw1208j-alt/INDUSTRY-MAP/releases/download/g5b-raw-v1/{}" -o "bundles/{}"' < required_assets.txt
if [ "$primary" = 1 ]; then
  mkdir -p public_sources
  curl -fsSL 'https://kind.krx.co.kr/external/2018/03/12/000072/20180312000191/00636.htm' -o public_sources/celltrion_20180312.htm
  curl -fsSL 'https://kind.krx.co.kr/external/2019/03/12/000725/20190312001852/00591.htm' -o public_sources/celltrion_20190312.htm
  curl -fsSL 'https://kind.krx.co.kr/external/2022/01/13/000306/20220113000975/00636.htm' -o public_sources/celltrion_20220113.htm
  curl -fsSL 'https://kind.krx.co.kr/external/2014/11/07/000606/20141107001337/10001.htm' -o public_sources/halla_20141107.htm
  python3 official_evidence.py intake --fetch
fi
mkdir -p logs; pids=()
go() { local n=$1; shift; ( "$@" > "logs/$n.log" 2>&1 && echo "통과 $n" || { echo "실패 $n"; tail -20 "logs/$n.log"; exit 1; } ) & pids+=($!); }
finish() { local bad=0; for p in "${pids[@]}"; do wait "$p" || bad=1; done; pids=(); return $bad; }
# 1) 시험. 서로 독립이라 함께 돌린다.
go unit_new python3 test_canonical_unit.py
go real_new python3 test_canonical_real.py
go unit_r6 python3 test_replay_r6.py
go unit_pilot python3 -m unittest g5c.test_replay g5c.test_pit_facts g5c.test_f02_check
go unit_r5 python3 test_order_policy.py
go unit_r3 env PYTHONPATH="$PWD/g5c" python3 independent/test_exact_unit.py .
go oracle_r6 python3 independent/test_r6_oracle.py archive_result.json
finish
# 2) R3 → R4 → R6 (한 번에 이어서 실행된다), 전수 집계
go r3_r4_r6 python3 run_r6.py intake
go census python3 census.py
finish
# 3) 비공개 계약과 맞춰 보는 단계는 그 파일이 있을 때만
if [ -f g5c/run_fin_r4.py ]; then go fin python3 -m g5c.run_fin_r4; finish; fi
if [ "$primary" = 0 ]; then sha256sum --quiet -c RESULTS.sha256 && echo '결과가 보관본과 바이트까지 같음'; fi
