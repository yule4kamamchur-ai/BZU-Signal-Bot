"""ZenAlgo PAPER defaults. All times in UTC seconds, rates as fractions."""
SYMBOLS = tuple(s + "_USDT" for s in "SOL LINK LTC APT ORDI SUI NEAR".split())
START = 100.00
RISK_MIN, RISK_TARGET, RISK_MAX, RISK_CAP = 2., 2.5, 3., 5.
LEVERAGE, SLOTS = 5, 2
MAX_COST_R, BE_R = .20, 1.
TAKER_FALLBACK, SLIPPAGE = .0006, .0002
ATR_LENGTH, ATR_BUFFER, NEAR_ATR = 14, .25, .30
DELTA_LENGTH, DELTA_MA, DELTA_KIND = 14, 9, "EMA"
SPIKE_LOOKBACK, SPIKE = 20, .80
VECTOR_LOOKBACK, ELEVATED, CLIMAX = 10, 1.5, 2.
TAPE_MIN_TRADES, TAPE_COVERAGE = 10, .95
AVG, BAND_SD = 100, 2.
EMAS, MAS = (13, 21, 29, 38, 47, 56), (13, 21, 50, 200)
SQUEEZE_ACTIVE, SQUEEZE_WARNING = .010, .025
MACRO_LOOKBACK, BREADTH, MACRO_FLAT = 24, .60, .001
OI_FLAT, PRICE_FLAT = 0., 0.
BINS, VA, DITCH_THRESHOLD = 48, .68, .25
MAX_REBUILD_BARS, NAKED_DAYS = 1600, 30
RANGE_STEP, EXTENSIONS = .25, 4
VEIN_BANDS = (1, 2, 3)
PIVOT, ANCHORS, CHANNEL_VA = 3, "WICKS", .70
FVG_VECTOR, FVG_FILL, FVG_LOOKBACK = True, .50, 200
BAR_SECONDS, HISTORY = 3600, 1600
CYCLE_SECONDS, MAX_QUOTE_AGE, SIGNAL_AGE = 120, 90, 900
HTTP_GAP, TIMEOUT, COOL_OFF = .25, 12, 120
FUNDING_PAGE, API_BARS = 100, 2000
USE_SPOT, USE_TAPE = True, True
CHART_LENGTH = 80
SPOT_WINDOW = 3

# Safety bounds for edits to the calibration values above.
if not (0 < RISK_MIN <= RISK_TARGET <= RISK_MAX <= RISK_CAP <= 5
        and 0 < SLOTS <= 2 and 0 < LEVERAGE <= 5 and 0 < MAX_COST_R <= .20):
    raise ValueError("unsafe PAPER configuration")
TOUCH_SEPARATION = 1  # completed bars entirely away from the level

# Initial calibration defaults (review after 20–30 closed PAPER trades):
# delta/vector windows, squeeze, breadth, bins, proximity and ATR buffers.
# Account size and risk/leverage/cost limits above are hard constraints.
TOUCH_ATR = .25
LEDGER = "bzu-paper-20261229-01"

# MEXC adaptation, not proprietary ZenAlgo weights. Calibrate on unseen PAPER data.
MIN_NET_RR = 1.50
READY_SCORE, DIRECTION_GAP = 65, 12
MIN_ACTIVITY, EXPANSION_VOLUME, MAX_BASIS, STABLE_LIMIT = .55, 1.3, .006, .005
MAX_SIGNAL_DRIFT, CHANNEL_TILT = .55, .035  # ATR
MINUTE_HISTORY, BASIS_WINDOW, COMPRESSION = 1440, 30, 12
COMPRESSION_WIDTH, RELEASE_ROC, BASIS_Z = 3.2, .45, .55
MAX_OI_GAP = 180
SESSION_WINDOWS = (("ASIA","Asia/Tokyo",9,16), ("EU","Europe/London",8,16),
                   ("US","America/New_York",9,17))
GRID = (.382,.5,.618)
ABC = (1.,1.272,1.618)
WEIGHTS = dict(volume=12,delta=18,oi=12,basis=8,stable=5,trend=15,
               structure=10,value=10,relative=5,vector=5)
DEFENSIVE_RISK, REGIME_FLOOR, REGIME_ALIGNED = 2.15, -3, 2
TIER_A, TIER_B = 85, 75
if sum(WEIGHTS.values())!=100 or not RISK_MIN<=DEFENSIVE_RISK<=RISK_TARGET:
    raise ValueError("invalid system configuration")
