# 한다리 종목선택 실험실

[GitHub Actions의 Valuation Lab](https://github.com/jsw1208j-alt/INDUSTRY-MAP/actions/workflows/valuation-lab.yml)에서 브랜치의 실행을 열고 `valuation-lab-preview`를 내려받는다. 압축을 풀고 `index.html`을 브라우저에서 연다. HTML에는 입력 데이터와 계산기가 포함되어 있다. 다운로드 후 오프라인에서도 매수 종목 수와 거래비용을 변경하면 재계산된다.

```sh
node valuation-lab/build.mjs
```

빌드는 기존 연구의 여섯 성과를 대사하고 `valuation-lab/dist/index.html`을 생성한다. 입력은 한다리 24개 업종·72개 종목 실험의 월별 점수와 종목 가격수익, 당시 거래 가능 여부, 시장 충격 계수다. `scores.json`은 기존 재현 패키지를 압축 해제한 폴더에서 `generate.py`를 사용해 다시 만들 수 있다. 점수는 정상화 이익·마진·매출 변화·가격 흐름으로 계산한 연구 추정치다. v0.2 적정가치와 공급망 분석 연결은 개발 항목이다. 최대낙폭은 월별 평가 시점 기준이며 배당은 제외한다. 기준은 72개 동일비중이고 초기 매수와 최종 청산 비용을 포함한다.
