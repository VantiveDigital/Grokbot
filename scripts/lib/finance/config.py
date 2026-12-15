"""Proposed management conventions for Nik to review. None of these is a fact about the account."""
DEFAULTS = {
    "targets_minor": [350000, 500000, 1000000],
    "plan_price_minor": 19700,
    "horizon_weeks": 13,
    "model_months": 12,
    "settlement_days": 7,            # card payment to bank, calendar days. A cautious planning figure
    "stress_delay_days": 14,         # extra delay on receipts in the stress case
    "fee_estimate_bps": 150,         # used only when that customer has no observed fee, and labelled
    "fee_estimate_fixed_minor": 20,
    "trial_notice_days": 7,
    "duplicate_window_days": 1,      # two kinds of evidence for one cost, this far apart, become a pair to check
    "payment_grace_days": 7,
    "payback_horizons": [30, 60, 90],
}


def load(override=None):
    unknown = set(override or {}) - set(DEFAULTS)
    if unknown:
        raise ValueError(f"unknown config keys: {sorted(unknown)}")
    return {**DEFAULTS, **(override or {})}
