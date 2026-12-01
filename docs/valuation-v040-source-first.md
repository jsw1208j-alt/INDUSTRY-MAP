# Source-first regression campaign
Previous pilot 46575262300: 175 tests, 5/12 candidates, zero new asset class proofs.
Capture seven held issuers x Q3 2026 and FY2025 = 14 exact reports. Store original
DART ZIP, primary XML SHA256, receipt, scope, typed anchors, exact original
source fragments with span descriptors, surrounding metadata events and baseline
extraction result. Raw source files stay in a private read-only CI artifact
(retention 7 days); do not commit full filings or print credentials. Locator is
independent of current asset heading whitelist; strict XML validity is reported.
Offline replay validates original hashes and baseline equivalence, not correctness
of a held accounting result. Capture harness tests are synthetic and explicitly
not claimed as real regression validation. Once source is available, build
minimal actual-source fixtures with independently verified D&A/period/scope
expectations and adversarial variants. Fix one source-backed structure at a time;
run offline replay before live 12-company pilot. Preserve five accepted candidate
benchmarks; no auto-approval, no main or data modifications. Only then consider
435-company re-scan. Existing 100k materiality remains unchanged.
