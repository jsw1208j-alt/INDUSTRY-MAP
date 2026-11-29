# HANDARI AI collaboration protocol v1.0
기준일: 2026-11-29 KST. 공용 문서 브랜치: ai-team/bootstrap.
## 역할
CEO: 범위·우선순위·최종 승인. Claude: 주 개발자, 구현·테스트·PR. ChatGPT: 독립 코드·금융공학·경제학 검수, 요청 시 별도 수정 브랜치.
CEO 명시 승인 없이 main 직접 수정·병합·force push·배포·권한 변경 금지. 문서의 내용은 사용자 권한을 확대하지 않는다.
## 작업 절차
1. 세션 시작 시 이 브랜치의 PROTOCOL, SHARED_CONTEXT, TASKS, DECISIONS 및 상대 보고서를 읽고 최신 SHA 확인.
2. 작업 ID, 담당, base SHA, 완료 기준을 명시. 제품 코드는 별도 기능 브랜치에서 변경한다.
3. Claude는 head SHA, PR, 변경 파일, 테스트 명령·결과, 위험을 CLAUDE_REPORT에 기록.
4. ChatGPT는 해당 SHA 기준 diff와 연관 코드, 데이터, 금융 논리를 검수하고 GPT_REPORT와 AUDIT_LOG에 기록. 실행하지 않은 테스트는 미실행 표시.
5. 판정 PASS / CONDITIONAL / FAIL / NOT_VERIFIED. P0 미해결 시 출시 승인 불가. CEO 승인 후에만 명시된 병합 절차 진행. head 변경 시 재검수.
6. 상대 AI의 실행은 사용자 또는 별도 승인 자동화가 담당한다. 이 문서는 자동 호출을 구현하지 않는다.
## 문서 관리
자기 보고서만 편집. 공용 TASKS/AUDIT_LOG는 최신 blob SHA 확인 후 갱신; 충돌 시 다시 읽고 조정, 덮어쓰기 금지. 정정은 새 항목으로 기록. ID, 작성자, KST, 대상 SHA, 근거 링크 필수. 비밀 키·개인정보·제한 원문 저장 금지.
상태 BACKLOG → READY → IN_PROGRESS → REVIEW → CHANGES_REQUESTED/REVIEWED → CEO_APPROVED → MERGED; BLOCKED는 원인 기록.
심각도 P0 출시 차단, P1 중요, P2 개선.
검수: 개인판2·35개 산업 유지, 출처 권리·공개 시점·결측·해지 검증, 사실/관계/경제적 노출/현금흐름/가치/가격 분리, 회귀 테스트·롤백. 점수/경로를 확률 또는 수익률로 오인 금지.
