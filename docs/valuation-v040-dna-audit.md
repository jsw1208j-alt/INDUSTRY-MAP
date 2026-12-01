# V0.4.0-A / DART D&A phase 1

Base: 1756363ee1ca4b82f8042b9e0dedcaf8a8fb36be; source snapshot 2026-11-30. 115/555 DART companies have numeric TTM D&A; 440 lack it. SEC: 263/287. Twelve sampled missing DART cards also lack _cov.dna; this is not a census of underlying filings. A sample of five positive cards has matching values. Current extractor is CF-only, narrowly matches names, may double-count overlaps, and needs three cumulative observations for TTM.

Verified real example: Samsung Electro-Mechanics consolidated 2025 cash-flow statement references note 25 for cash generated from operations, without a standalone D&A line in the main CF statement: https://kind.krx.co.kr/external/2026/02/12/001483/20260212003493/00591.htm (not an API response). A note ingestion pathway remains necessary; do not claim all 440 gaps are caused by name matching.

Changes: explicit combined/individual names and standard adjustment IDs; no impairment/accumulated depreciation; deterministic conflict/overlap handling; no missing-to-zero, exact integer KRW; no isolated depreciation as total D&A; current/prior-year YTD and prior annual diagnostics; negative TTM and known scope mismatch withheld. More conservative rules may lower existing coverage. Existing SEC parser unchanged. No historical data overwritten, no new company estimates. Existing same-quarter fin_snap behavior unchanged; a separate versioned snapshot upgrade is required before publishing recovered data.

Tests: python -m unittest -q test_build_cards.py test_dart_dna_v040.py test_fin_v2.py
New test cases use fabricated rows, not verified company financial data. Live DART refresh and note extraction are not part of this commit. Do not merge into main until tests and real-data comparison are reviewed.
