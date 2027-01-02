# R16-02 • PAPER

Set `MOON_VWAP_FAILSAFE_ENABLED=1` only after approval. Unset or set to 0 to restore the previous calculation at the next workflow handoff. The old behavior raises on a zero-volume H1 anchor. No change to persisted positions or history is required.

The switch isolates a zero-volume D/W/M window after market validation. Missing anchors are null, the composite is UNKNOWN and the affected symbol has no executable candidate or readiness vote. The same protection covers closed UTC-day M1 bars with no positive volume before the first H1, where the prior fallback used a rolling 24-hour price. With valid data the original calculation resumes. Ordinary market input validation and throttling are unchanged.

The PAPER owner, fast observer, bridge and research book all accept a missing daily trail. Existing stops including Profit Lock stay in force. BE, SL, TP and funding still run under their original conditions. A new VWAP lock requires a usable daily anchor. This does not recover unavailable quotes, gaps in position replay or malformed exchange data.

Run `python3 -m unittest -v test_vwap_failsafe`. Offline tests use simulated data and the original owner. The six unaffected symbols are compared with identical market breadth including the same zero-volume observation, with only the failed symbol's analysis replaced in the control.

## Day02 cutoff proof (separate reviewed follow-up)

A validated M1 suffix may begin after UTC midnight. Zero volume in this suffix does not invalidate closed same-day H1 with positive volume. In this case `minute_scope=PARTIAL_ZERO`: retain the H1 D/W/M anchor values and valid H1-derived trail; composite and new geometry remain UNKNOWN because the M1 daily range has no positive volume (do not silently use a rolling 24-hour range). A complete elapsed-day M1 grid of zero volume which contradicts positive current-day H1 is `H1_M1_CONFLICT`: D is null, no new VWAP lock; existing stop remains protected. A day without positive closed M1 before the first H1 is `NO_CURRENT_H1`, with no substituted prior-day anchor. If no closed M1 is supplied despite an existing H1, report `NO_CLOSED_M1`; an unfinished or future M1 never counts as positive coverage. Complete zero coverage and zero H1 is `ZERO_DAY`. These diagnostic reasons are OFF unless the existing approved flag explicitly equals 1. Ordinary positive-data behavior and original rollback remain unchanged.

Independent `test_vwap_cutoff_day02` checks truncated suffix, complete conflicting coverage, current/future M1 rejection, current UTC boundary, original position and research-book lifecycle, plus read-only export. Dashboard fixture checks null values and missing engine/suite, exact signal reason, no fabricated 0 line, and existing trade SL/TP visibility. No new exchange request, no new flag, no active state migration.
