"""DataForSEO client with hard spend guards.

- balance() checks GET /appendix/user_data (free) before any paid call.
- Every paid call is made ONCE (no retries: a retry spends again).
- A Budget object refuses a call that would push spend past --max-cost.
"""
import os

import requests

from .common import redact

BASE = "https://api.dataforseo.com/v3"
UK_LOCATION_CODE = 2826
USD_PER_LOOKUP_LIVE = 0.002  # Groundwork's planning price per Live SERP lookup
_S = requests.Session()


class DfsError(RuntimeError):
    pass


class BudgetExceeded(DfsError):
    pass


def _auth():
    login, pw = os.environ.get("DATAFORSEO_LOGIN", "").strip(), os.environ.get("DATAFORSEO_PASSWORD", "").strip()
    if not (login and pw):
        raise DfsError("DataForSEO credentials missing (DATAFORSEO_LOGIN / DATAFORSEO_PASSWORD)")
    return (login, pw)


def balance():
    r = _S.get(f"{BASE}/appendix/user_data", auth=_auth(), timeout=20)
    try:
        j = r.json()
    except Exception:
        raise DfsError(f"balance check failed: HTTP {r.status_code}")
    if j.get("status_code") != 20000:
        raise DfsError(redact(f"balance check failed: {j.get('status_code')} {j.get('status_message')}"))
    return float(((j.get("tasks") or [{}])[0].get("result") or [{}])[0].get("money", {}).get("balance") or 0)


class Budget:
    def __init__(self, max_cost):
        self.max_cost = float(max_cost)
        self.spent = 0.0
        self.calls = 0

    def check(self, next_estimate):
        if self.spent + next_estimate > self.max_cost + 1e-9:
            raise BudgetExceeded(f"budget cap ${self.max_cost:.2f} reached (spent ${self.spent:.4f})")

    def add(self, cost):
        self.spent += float(cost or 0)
        self.calls += 1


def post_once(path, body, budget, est_cost):
    """One paid POST. Never retried. Returns the envelope; raises on non-20000."""
    budget.check(est_cost)
    try:
        r = _S.post(f"{BASE}{path}", json=body, auth=_auth(), timeout=90)
    except requests.RequestException as e:
        # Unknown whether it was charged; count the estimate to stay safe.
        budget.add(est_cost)
        raise DfsError(f"network error: {type(e).__name__}")
    try:
        j = r.json()
    except Exception:
        budget.add(est_cost)
        raise DfsError(f"HTTP {r.status_code} (no JSON)")
    task = (j.get("tasks") or [{}])[0]
    budget.add(task.get("cost", j.get("cost", 0)) or 0)
    if j.get("status_code") != 20000:
        raise DfsError(redact(f"DataForSEO {j.get('status_code')}: {j.get('status_message')}"))
    return j


def preflight(estimate, max_cost, min_left=1.0):
    """Refuse before spending: estimate over cap, or balance too low. Returns balance."""
    if estimate > max_cost + 1e-9:
        raise BudgetExceeded(f"estimate ${estimate:.2f} is over --max-cost ${max_cost:.2f}; refusing")
    bal = balance()
    if bal < estimate + min_left:
        raise BudgetExceeded(f"balance ${bal:.2f} too low for estimate ${estimate:.2f} (+${min_left:.2f} reserve)")
    return bal
