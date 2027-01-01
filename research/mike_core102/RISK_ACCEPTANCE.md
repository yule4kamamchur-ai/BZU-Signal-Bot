# CORE10.2 — independent native moving-position and ownership acceptance

Base PR57 `a8da0ab290e26c1f0f56d768497b71b02e800835`, PR59 position review `3a846cae538b5aa7b57adbbe30b42ca5accf4d96` read. Independent tests target the new owner implementation (`OwnerReplayFeed`, owner-mode `advance`, `manage_account`, `process_batch`, `run_window`) in №5's local reviewed workspace. Only deterministic disposable fixtures, local bare Git, and read-only native snapshot evidence. No production orders/ledger/flags, no real exchange requests. Tests must be run on the combined reviewed build before deployment; no new risk rule.

## New causal regression exposed by repeated 2-second management

Old native `advance` on PR57 overwrote `fast_partial` on every current fast upgrade within the same minute. Both-side measured red witness: initial SL `98 / 102`; verified favorable BBO at t364 gives BE `100.143 / 99.86`; next t366 gives Profit Lock `103.2 / 96.8`. The stored oldest initial stop was replaced by the newer BE. A completed M1 [360,420) had low 99 (LONG) / high 101 (SHORT), never crossing original SL, and close 103.7 / 96.3 remained safe relative to PL. Old path falsely exits BE_STOP −0.15510044 USDT on both sides by treating an ambiguous earlier extremum as a later BE touch. Separate actual original-SL touch low97/high103 was wrongly relabelled BE_STOP. This is a reproducible **latent native defect under repeated owner ticks**, not a demonstrated live loss in the old 120-second runtime.

Engineer owner-mode retains the earliest pre-upgrade level/reason within a minute. Subsequent true BBO protective touches remain authoritative; conservative closed-M1 ambiguity uses the original stop first, never fabricates an order from an impossible retrospective BE/PL. SL/TP/BE geometry and thresholds unchanged. The old ordinary scan is not granted a new intercycle execution mode by these tests.

## Independent native path: 7/7 PASS

`test_core102_native_risk.py` calls actual owner-mode `advance` with `OwnerReplayFeed` and complete causal `ReplayEvidence`, not fake observer events or reset cursors. Both LONG and SHORT:

- two sequential BE and PL changes in one M1, oldest baseline remains; ambiguous earlier adverse extremum cannot fabricate BE close;
- actual closed-M1 original SL touch still receives native STOP priority;
- later verified executable BBO crosses true PL, one terminal action with exact net, quantity/risk/margin intact;
- executable-side STOP while midpoint stays inside;
- midpoint-only TP cannot close; marked at fresh BBO and actual later executable TP closes using native net economics;
- repeated/older BBO, missing closed M1 or incomplete settlement frontier reject with position unchanged; complete later prefix moves cursor honestly;
- fast owner refuses hour boundary without fake settlement proof, ordinary native owner then charges known hourly funding exactly once before STOP (both funding signs) and reconciles terminal net. No risk release before observed terminal.

## Independent actual state-level owner/local publication: 8/8 PASS

`test_core102_owner_risk_runtime.py` invokes real `manage_account`/`process_batch` and actual `run_fast_owner` with `management_source`, no caller-supplied AccountReceipt. The real owner creates detached post-management evidence. A held-symbol quote update never reuses stale margin. Both sides moving adverse mark lowers free margin, advances `checked` to tick floor (not scan anchor), and same candidate rejects SIZE. Later actual bid/ask STOP frees risk exactly once; only other ranked candidate may be admitted, just-closed set and scenario terminal state survive. Next genuine BBO manages newly opened position, prior history unchanged/no duplicate. Verified receipt includes quote clocks but not actual exchange fill time. Existing quantity/risk/lev/initial SL/TP immutable.

Two-held-symbol partial proof: verified first STOP or BE upgrade can persist while missing second quote/funding leaves the other position unchanged. No AccountReceipt or admission, equity/pnl/free UNKNOWN (`None`), peak/MDD/attribution preserved; only later full fresh account proof permits actual slot reuse. Exact independent local Git partial protection generation confirms no fabricated equity or premature admission. Duplicate/conflicting settlement and older book HOLD. Local bare Git CAS proves two sequential acknowledged generations (management-only, then terminal close+other entry) with exact parent chain and exact three local fixture blobs; no live dashboard equivalent claimed. Pre-push failure leaves old authoritative remote held-position state and no terminal acknowledgement. Lost ACK after second push recovers exactly same child, one closure/one new entry, durable local scan claim refuses duplicate restart. No fabricated slot release or synthetic funding.

Combined independent targeted **15/15 PASS**, including 7 native tests + 8 actual state/owner tests. This is in addition to №5's own tests and the earlier PR57 independent contracts. Reproduction from combined build:

```
python -m unittest -v test_core102_native_risk test_core102_owner_risk_runtime
```

## Current native reference (unchanged active PAPER, not CORE10.2 efficacy)

31.12.2026 23:34:39 Kyiv `zenalgo-state` SHA `9d9f08f79df9925486af98fe2c8e485679216d35`, `zenalgo_state.json` blob `9e7b8a1a0a660ff96abd4cbfd85b665687f7b751`, native revision `3eb89f2e`: 36 closed, latest LINK SHORT STOP −2.4976077 is preexisting. LTC SHORT remains open E39.78/SL40.16/TP39.04, risk2.148, margin42.72372, funding0, unrealized−1.8258, observed MFE+.6444/MAE−1.7184 gross, health UNKNOWN. Balance69.09012757, equity67.26432757, HTTP429=0. No attempted activation from these observations.

**GO for the scoped Draft fixture-tested work, HOLD hosted live activation.** Real hosted complete causal funding/closed-bar evidence, transport ownership, durable remote publication/recovery and actual 2-second owner/position cadence require separate acceptance; don't confuse local Git fixture ACK with production. No new live P&L evidence or increased execution risk.
