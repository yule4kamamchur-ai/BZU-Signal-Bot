# MOON CORE9 independent research bundle
31 December 2026; frozen active main e36cbf707e3f763129a24cb88cfa55d947a65ed0, Draft PR48 a1df0231c0a3ea67261921c30edafb00285d320e, source zenalgo-state ccfa6b5e1232da34da638ac7c71ef458d828b1c8 (16:08:02 Kyiv). Research-only; branch does not change any production source, workflow, runtime, trade, fee, risk or history. Not intended for merge or activation.

- CORE9_REPORT.md — consolidated evidence and 12 acceptance criteria.
- HANDOFF.md — specific files, reproducible defects, minimal proposed changes and regression tests for primary developer.
- audit.md — independent evidence and limits.
- verify_snapshot.cjs / baseline_ccfa6b5e.json — native ledger verification; independent Node executable and exact baseline verified, synthetic open costs and duplicate/mode cases.
- strategy.md, strategy_protocol.md, strategy_entry_audit.cjs, strategy_trades.json — exact 32 entry receipts, A–F and 10 strategies. Pure calculation functions checked independently in Node on causal inputs; full local git-show CLI wrapper not run.
- obstruction_validation.md/cjs, obstruction_protocol.md, obstruction_events.json — separate same-era research-book comparisons, no native performance claim.
- calibration.md, core9_calibration.py, indicators_snapshot.json — 21 models; offline exact snapshot run and optional PR48 local internal checks; vendor numerical parity unavailable.
- factor_ablation.md/cjs, factor_ablation_manifest.json, factor_ablation_evidence.json — verified 229 immutable cuts, actual algorithm ran on raw fetched states and reproducible exact output; CLI syntax check, full local raw-file CLI not run.
- market.md — verified market-data, actual Delta, revisions, OI and time continuity evidence. Full market archive scripts and SHA manifest in the privately delivered market ZIP.
- risk.md, risk_replay.cjs — model A–G replications. Full reproducible compressed model inputs and result manifest privately delivered in risk ZIP; do not confuse this with native state.
- engineering.md, engineering_manifest.md, engineering_reproduction.md — data coverage, execution receipts and replay fixtures. Full native ZIPs and exact receipts privately delivered in engineering ZIP. Documents do not replicate raw, large source archives here.

Run only against already-fetched immutable Git states and locally available archive files. No exchange/network calls from the research scripts except explicit local Git reading. Public branch contains only research documents, aggregated public evidence and standalone code. No hosted production CI was run for this research-only branch; test evidence is specified separately in each report. Do not use retrospective profits as live evidence.
