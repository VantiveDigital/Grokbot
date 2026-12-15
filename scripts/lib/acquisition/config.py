"""Proposed defaults. Every number here is a convention to review, not a fact about the account."""
DEFAULTS = {
    "attribution_window_days": 30,
    "attribution_sensitivity_days": [7, 28],
    "payment_grace_days": 7,
    "min_mature_signups": 10,       # below this no creative, source or scaling winner is named
    "min_ad_linked_share": "0.80",  # below this ad-level results are withheld
    "spend_tolerance_minor": 0,     # any unexplained gap to the control total blocks scaling
    "sales_hours": [9, 18],         # weekday business hours for speed to contact
    "evidence_days": 7,             # a recommendation expires after this
}


def load(override=None):
    unknown = set(override or {}) - set(DEFAULTS)
    if unknown:
        raise ValueError(f"unknown config keys: {sorted(unknown)}")
    return {**DEFAULTS, **(override or {})}
