# CORE10 №4 — risk / lifecycle causal publication audit

**Read-only**, source main `3eb89f2e0954e7eb163ae27aed4096df79e953e8` (PR54/55); initial active revision `444342b5`. Native immutable `zenalgo-state` evidence 32 snapshots d0e614e9→c33ec2ee, scan window 31.12.2026 21:06:12→22:08:39 Kyiv; 4 scans on 444342b5 and 28 on 3eb89f2e. Exact source SHAs, Git tree blob IDs and Git committer timestamps (local commit, not verified public receipt) in `RISK_MANIFEST.json`. Source state was read through the GitHub connector. No exchange GET, modification to trading rules, ledger/positions, flags, ALFA, or main.

## Native findings (not a replay of frozen CORE9)

- Initial 35 closures all 35/35 retained identically in final source state; one new closure (carry-over LINK SHORT, opened before CORE9B). Result **−2.4976077 USDT**, reason STOP, gross terminal −2.3919000 USDT, fee entry 0.05261466 and exit 0.05309304, funding 0. Arithmetic reconciles exactly. Observed MFE +1.96350 USDT (0.786R gross), MAE −2.39190 (−0.958R gross), terminal explicitly included (`OBSERVED_INCLUDING_EXIT`). Not enough for +1R BE trigger. Does not prove strategy loss from new code because entry preceded it.
- New LTC SHORT (opened 22:06:49 Kyiv), Avenger Flow PBV, entry 39.78, SL 40.16, TP 39.04, risk 2.148 USDT, margin 42.72372 USDT, 5×; net RR 1.80, cost_r .0875, open −.1611 mark. Entry actual strict flow missing; not a completed outcome.
- Final balance 69.09012757, equity 68.92902757, historic mixed-revision WR 27.7778%, PF .475228, n=36; not CORE10 efficacy. 30/32 snapshots one position, 2/32 zero; 0 snapshots two. Max observed risk 2.4976077 ≤5, no leverage/risk/account arithmetic violations, `429=0` in all 32. Free margin minimum 16.51117.
- **7 symbol-cycle SIZE refusals (9 route-level native receipts), all 9/9 exact FREE_MARGIN**: symbols LTC, SUI, ORDI, required margin 19.28608–40.91688 USDT, actual `free` 16.76112–18.26082, shortfall 1.98935–23.97722. In every receipt actual contract quantity is below the minimum to reach 2 USDT risk; no evidence of redundant slot gating. Leverage already capped ×5. Do not weaken min risk or raise leverage/capital/start. Two-slot fixed-fill comparison retains the same 2 observed identities (1 carry-in, 1 right-censored open); no modeled opportunity replacement, no 2-slot superiority proof. Keep 2 slots.
- Health: all 30 active-position assessments in this new window `UNKNOWN` (missing data); no new AT_RISK/WEAKENING/INVALIDATED signal. Three alternate exit variants **UNKNOWN, n=0 modeled exits**, not zero incremental return. Do not change exits from this sample.

## New causal research defect and isolated correction

Native LINK `closed=1798747200` (22:00:00), timestamp of closed-M1 bar start, despite still explicitly retained open in native review at 22:00:42.714653; first committed closed witness a940d831 at 22:02:46. These are not contradictory execution facts: the nominal bar has coarse interval information, but its label is **not a proven exact capital-release time**. Existing `research/core81.py:30` (`closed > opened`) can prematurely clear a fixed-fill portfolio slot by treating a bar-open label as true closure. `research/core.py` and `research/final_v3.py` similarly compare health timestamps to nominal `closed`. This cannot justify any live trading mutation; the exact matching counterfactual overlap is absent in this 1-close sample.

New strictly offline `risk_audit.py` models a conservative first-committed closure boundary, rejects ambiguous equal-second release, validates native SIZE receipt arithmetic and account invariants, and requires a later BBO after the committed health trigger before estimating a hypothetical early-exit net. It rejects stale/pre-trigger data; missing health stays UNKNOWN/null. It surfaces native terminal gross versus MAE/MFE, not a full path or guaranteed execution. Missing or later funding events invalidate an early-exit proxy; no use of accrued funding that postdates the quote. No changes to old production timestamps, legacy research contracts or ledger; module is independent.

### Reproduction

From a local repository with manifest SHAs fetched (native state branch), execute:

```
python -m research.mike_core10.risk_audit --manifest research/mike_core10/RISK_MANIFEST.json --repo /path/to/repo
python -m unittest -v test_core10_risk_audit
```

For an already projected immutable witness use `--witness path.json` instead (no git required). `RISK_RESULTS.json` is output from a connector-derived compact witness with these exact source blobs. The CLI `--manifest` checks blob SHA and reads the original native JSON. Tests cover bar-open premature release, first-commit chronology, terminal net/MAE reconciliation, post-signal BBO ordering, SIZE arithmetic, and malformed/nonmonotonic evidence. **6/6 PASS**. Live `Paper` state unchanged; no new exchange calls.

**Verdict: HOLD all risk/slot/exit rules; GO on independent research-only chronology audit, not live change.** Actual native closure time finer than the M1 interval, missing flow/health, right-censored LTC and insufficient independent sample remain open. No claims of profitability or 2-slot superiority.

## Optional new-closure telemetry (separate isolated code)

Flag `MOON_CLOSE_CHRONOLOGY_TELEMETRY=1`, default absent/OFF; rollback unset or `0`. `zenalgo_close_chronology.py` and three annotation points **after** already-authorized owner terminal transitions in `zenalgo.py:advance` distinguish `VERIFIED_BBO` quote exchange/collector receipt clocks, `M1_INTERVAL` nominal start/end and local owner bars-return witness, `SNAPSHOT_MARK` timestamp provenance or UNKNOWN. `owner_detected_at` is separate. Actual exchange fill and remote publication remain null. No changes to `closed`, economics, quantities, SL/TP/BE/Profit Lock, risk, slots, settlements, existing close history, runtime order or APIs. No workflow flag activation. A helper failure is fail-safe; an existing chronology receipt is never overwritten. Exact owner regression tests exercise STOP, TAKE_PROFIT, MANUAL, BE_STOP, PROFIT_LOCK_STOP, early and later verified BBO, M1 and current ticker paths, both sides, and prove ON differs from OFF only by one `close_chronology` field. **7/7 targeted tests PASS**, plus 6/6 independent research audit tests.
