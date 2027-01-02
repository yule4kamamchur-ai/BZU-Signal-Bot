# R16-02 • PAPER

Set `MOON_VWAP_FAILSAFE_ENABLED=1` only after approval. Unset or set to 0 to restore the previous calculation at the next workflow handoff. The old behavior raises on a zero-volume H1 anchor. No change to persisted positions or history is required.

The switch isolates a zero-volume D/W/M window after market validation. Missing anchors are null, the composite is UNKNOWN and the affected symbol has no executable candidate or readiness vote. The same protection covers closed UTC-day M1 bars with no positive volume before the first H1, where the prior fallback used a rolling 24-hour price. With valid data the original calculation resumes. Ordinary market input validation and throttling are unchanged.

The PAPER owner, fast observer, bridge and research book all accept a missing daily trail. Existing stops including Profit Lock stay in force. BE, SL, TP and funding still run under their original conditions. A new VWAP lock requires a usable daily anchor. This does not recover unavailable quotes, gaps in position replay or malformed exchange data.

Run `python3 -m unittest -v test_vwap_failsafe`. Offline tests use simulated data and the original owner. The six unaffected symbols are compared with identical market breadth including the same zero-volume observation, with only the failed symbol's analysis replaced in the control.
