"""Primary PAPER risk limits; independent research accounts retain their own rules."""
MAX_RISK = 15.0
MIN_LEVERAGE = 1
MAX_LEVERAGE = 5

# Frozen standalone admission economics from the working 100-USDT PAPER version.
# These values decide eligibility, not the real account's position size.
REFERENCE_BALANCE = 100.0
REFERENCE_MAX_RISK = 5.0
REFERENCE_MAX_LEVERAGE = 5.0

# Scale only monetary exposure; do not change detectors, R:R or price levels.
RISK_SCALE = MAX_RISK / REFERENCE_MAX_RISK
TRADE_ALLOCATION = REFERENCE_BALANCE
# RISK_SCALE is a ceiling for quantity scaling, not a compulsory trade size.
