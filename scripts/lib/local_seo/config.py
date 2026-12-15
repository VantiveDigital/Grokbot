"""Engineering defaults. Every value here is a pilot assumption, not a finding.

Each key carries a short label in ASSUMPTIONS so reports can say which rule produced
a result. Override with a JSON file (--config) or a dict in tests. The config hash is
written into every manifest so a run can be reproduced exactly.
"""
import copy

from .util import sha256_of

DEFAULTS = {
    # Section 07: term scoring
    "weights": {"fit": 30, "intent": 25, "demand": 20, "reachable": 15, "evidence": 10},
    "primary_min_known_weight": 75,
    "bands": [[70, "strong"], [50, "moderate"], [0, "weak"]],
    "portfolio_opportunities": 2,
    "local_volume_bands": [[500, 5], [150, 4], [50, 3], [20, 2], [1, 1], [0, 0]],
    # Section 10: comparisons
    "coverage_min": 0.90,
    "missing_cluster_size": 3,          # this many orthogonally adjacent missing points withholds a trend
    "min_days_between_runs": 0,         # spec: latest earlier completed run; client_success.py uses 7
    # Section 09: matching
    "match_requires_corroboration": True,
    # Section 11: competitors
    "milestone_min_points": 5,          # third-place observations needed before a numeric milestone
    # Section 12/13: actions and learning
    "review_after_days": 28,
    "observation_window_days": 28,
    # Section 15: economics (repository planning rates, unverified, USD)
    "price_usd": {"organic_live": 0.002, "maps_live": 0.002, "volume_task": 0.09},
    "worst_path_lookups_per_point": 3,
    "volume_attempts": 2,               # requested scope, then national fallback
    # Freshness, hours
    "freshness_hours": {"scan": 24 * 35, "volumes": 24 * 180, "onboarding": 24 * 365,
                        "reviews": 24 * 14, "delivery": 24 * 3, "gsc": 24 * 10, "groundwork": 24 * 36},
    # Reporting
    "legacy_client_display": False,     # legacy combined scans stay in Nik's brief only
    "live_enabled": False,              # no paid collection in this candidate
}

ASSUMPTIONS = {
    "weights": "Spec section 07 starting weights. Untested against a plain trade-term baseline.",
    "primary_min_known_weight": "Spec: primary needs confirmed fit, intent and 75 known weight points.",
    "local_volume_bands": "Engine choice: monthly local searches to a 0-5 rating. Bands not validated.",
    "coverage_min": "Spec pilot default: 90% common valid points.",
    "missing_cluster_size": "Engine choice: 3 adjacent missing points could hide a district.",
    "min_days_between_runs": "Spec says latest earlier run. Client Success uses 7 days. Nik to choose.",
    "milestone_min_points": "Engine choice: fewer than 5 third-place observations gives a habit, not a number.",
    "review_after_days": "Spec section 13 pilot window.",
    "price_usd": "Repository planning rates (dfs.py, keyword_volumes.py). Verify before any activation.",
    "worst_path_lookups_per_point": "Organic, then Maps, then Maps at a wider zoom.",
    "legacy_client_display": "Legacy combined scans cannot separate pack from Maps. Private only.",
}


def load(overrides=None):
    cfg = copy.deepcopy(DEFAULTS)
    for k, v in (overrides or {}).items():
        if isinstance(v, dict) and isinstance(cfg.get(k), dict):
            cfg[k].update(v)
        else:
            cfg[k] = v
    return cfg


def config_hash(cfg):
    return sha256_of(cfg)
