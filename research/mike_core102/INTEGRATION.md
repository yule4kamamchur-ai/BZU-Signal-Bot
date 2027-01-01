# MOON V3 CORE10.2 integration — Draft/OFF, 31 Dec 2026

Owner-approved isolated development; **no production activation/merge**, no
active PAPER or ledger mutation, no new exchange calls. Integrate only once;
do not merge these independent drafts separately on top of this combined build.

## Exact source stack

- Active main `3eb89f2e0954e7eb163ae27aed4096df79e953e8`.
- PR57 `9bea418c2b800c8e65bfe3316ca4a7abf97f718d`, includes PR56
  `198f1d863521f8be855269e6cdfd3ca7fd69f36a`; verified original tree
  `7dbb1bc65301b749f7ef03ef7233722e9df91907`.
- PR58 `c73f8fbd4ebb7d8e0f4f66560721e7d6ce3916b5`, original tree
  `a65aee8c01989eb3f986c47f5a46f1b9a42f57a0`, separate UI-only main base.
- PR59 `fafaef9d9846418419337bedcb8619b9496505fc`, tree
  `b632c6d2fff6acf418379858914b3708158601e0`, separate position review main base.

Applied both independent diffs on PR57 tree. Shared-file content semantically
checked. PR56 closure receipt previously bypassed by PR59 early true return:
added a separate `SNAPSHOT_BBO` basis, validated exact quote, timestamp,
executable side, trigger, native reason and observation witness. Actual exchange
fill and remote publication remain null. Prior `VERIFIED_BBO`, M1 interval,
legacy snapshot mark unchanged. Cross-flag tests verify both sides, only guard,
both flags, invalid evidence and fallback independently.

The position receipt was originally inside the intentionally hidden research
panel. The combined UI now displays a compact visible advisory badge only
when v2 receipt exists, outside hidden panels. It refreshes snapshot age every
second using existing UI timer (no network), suppresses numeric risk on stale
or unknown quote, and retains missing-evidence reason. No simulated order
confirmation from UI. New Node and Chrome fixtures cover this.

Merged base before new team patches: 366/366 Python PASS and Node watcher /
dashboard PASS; 23 chronology and position tests and 24 actual owner/risk
tests with overlapping three flags ON independently passed. All three OFF
smoke JSONs byte-identical to previous native main; 7/7 fixture, 429=0.
Local Chromium executable missing in this environment, hosted CI is the
required real browser check of final revision. No assertion of real 2-second
execution or profitability.

## CORE10.2 additional reviewed changes

- #1 strategy: 30 immutable new ordinary main snapshots 22:36–23:34 Kyiv,
  210 asset rows and 5040 native branch traces. 30 raw passes, 20 geometries,
  10 economic candidates, all 10 common 50/8, 0 fills. A validated rare
  missing/malformed Waves metric in shared extra-route evaluator could raise
  and interrupt other extra routes, or stale unavailable Waves could admit
  Momentum. `MOON_ROUTE_WAVES_AVAILABILITY=1` confines missing evidence to
  Momentum's own predicates/support. Valid fixture parity exact. No observed
  live Waves failure (210/210 available); no relaxation proposed.
- #2 calibration: all 10 strategies, 16 branch/family/OR modes x2 sides, 32
  positive synthetic fixtures, 188 isolated negative predicate mutations, 32
  actual synthetic native owner admits, 64 below common readiness/gap
  rejections, 60 BBO/margin checks. Legitimate Swing Map CV→Five Elements CV
  co-trigger is not two independent market opportunities. No proven live edge.
- #3 source: repeated cached REST ticker can relabel receipt clock; fast owner
  only consumes atomic WS BookWitness with actual original exchange/arrival,
  increasing exchange and nondecreasing arrival across rejected observations.
  Cached provider funding-page verification is standalone initial-scan
  evidence, not future schedule or live complete prefix.
- #4/#5: two flags `MOON_FAST_OWNER_ENABLED=1` AND
  `MOON_FAST_OWNER_MANAGEMENT_ENABLED=1` (default both OFF). Same isolated
  acknowledged fixture owner uses actual native advance and actual executable
  tick apply, complete causal supplied minute/funding prefix. No fake
  cursor reset. Earliest intra-M1 pre-upgrade SL retained across BE→PL;
  prevents retroactive close from pre-upgrade extrema. Real mark recalculated
  before native sizing; same-cycle closed identity disallows same symbol
  reopening. Valid independent protective STOP/BE still committed while a
  different position's frontier missing, but account receipt/free/equity/P&L
  unknown, peak/MDD preserved, no new admission or slot reuse until full
  confirmed fresh account. Fixture local Git direct-parent CAS, existing one
  lock, failed/lost acknowledgement and exact-retry tested. No second writer,
  no hosted caller, no new API request. Cross-hour currently HOLD in fast
  fixture; ordinary owner remains responsible for settlement and protection.
- Integrated fast/ordinary chronology: actual direct fast BBO uses VERIFIED_BBO;
  optional normal scan point uses SNAPSHOT_BBO. A direct fast owner cannot
  execute both paths in the same point. PR59 price-only advisory receipt
  refreshed after a held native fast tick, old structural evidence is explicitly
  not refreshed, not a new reversal/exit vote. Does not mutate native row,
  position signal, risk or exact cursor. Optional diagnostic failure cannot
  discard a valid native transition.
- Integrated projection: same scan parent retains analysis timestamp but
  later accepted owner generation increments existing revision/last_attempt
  clock (source clock, NOT claimed publication clock). Exact held/new entry
  BBO mapped read-only to current price, no native row rewrite or extra API.
  On absent/contradictory book mark display UNKNOWN, equity/free partial
  remain null and browser cannot interpolate from mismatched stale quote.
  Frontend post-owner live mark estimate requires timestamp later than
  original receipt and actual entry. Browser event index accepts later
  generation without claiming a later analysis scan, rejects older snapshot.
  OFF fixture JSON remains byte-identical.

## Main-engineer handoff: do not activate wholesale

Review this combined Draft **instead of** independently merging PR56/57/58/59.
Flags remain OFF by default. Earlier CORE10/10.1 flags retain their separate
semantics. A real hosted loop still requires an authenticated authoritative
same-owner complete M1/funding frontier, exact original books, durable remote
CAS/acknowledgement and cross-runner scan lease; local fixture marker and
synthetic sources cannot certify this. No VPS, second writer, paid relay or
implied actual 2-second production cadence. Funding conflict fail-stop and
hour-boundary handoff still need production recovery proof. No automatic
thesis INVALIDATED exit, no relaxation of shared risk/flow readiness or
asset list. Any strategy profitability and visual closed-source exact parity
require independent real data; these tests are engineering acceptance only.

## Final local and independent acceptance

Final exact integrated suite 417/417 Python tests PASS (root 42.589s,
independent #6 45.890s, 417 unique IDs). Node watcher, chart/dashboard and
position receipt tests PASS. Both-side direct owner/snapshot conflict six
independent in-memory cases passed. All three ordinary OFF fixture JSON
files byte-identical to main fixture. Disposable combined sixteen-flag ON
ordinary smoke 7/7, no open/closed positions, balance100, 47 mock requests,
HTTP429=0; no actual exchange GET. This is a compatibility smoke, not advice
to turn every flag on, not proof of live fast execution. Independent #6
GO for combined Draft/OFF; HOLD production. Hosted Chrome/CI to be
confirmed on exact newly created remote head.
