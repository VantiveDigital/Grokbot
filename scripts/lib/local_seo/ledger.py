"""Durable spend reservations (spec section 15).

Problem in the current scanner: map_grid.py checks the budget, then charges after the
request returns, across 12 threads and with no record shared between processes. Two
runners can both pass the check and spend the same balance.

Here every paid operation must hold a reservation first. A reservation is written inside
an IMMEDIATE SQLite transaction, which takes the database write lock, so concurrent
workers and separate processes are serialised on the one file. Amounts are integer
micro-dollars, rounded up. Caps apply per run, per client and per funding account
(portfolio). Each operation has an idempotency key: a second reserve for the same key
never creates a second spend. A timeout is marked uncertain and stays counted until a
person reconciles it. Nothing here retries, and nothing here calls a provider.
"""
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
import sqlite3
import time

MICRO = 1_000_000


class ReservationRefused(RuntimeError):
    pass


def to_micro(usd, rounding=ROUND_CEILING):
    amount = Decimal(str(usd))
    if not amount.is_finite() or amount < 0:
        raise ReservationRefused("amount must be finite and non-negative")
    return int((amount * MICRO).to_integral_value(rounding=rounding))


class Ledger:
    def __init__(self, path, clock=time.time):
        self.path, self.clock = path, clock
        with self._db() as db:
            db.executescript("""
            create table if not exists funding (account text primary key, cap_micro integer not null,
                balance_micro integer, balance_at real);
            create table if not exists caps (scope text not null, scope_id text not null, cap_micro integer not null,
                primary key (scope, scope_id));
            create table if not exists reservations (key text primary key, account text not null, run_id text not null,
                client text not null, amount_micro integer not null, state text not null, actual_micro integer,
                created_at real not null, updated_at real not null, note text);
            """)

    def _db(self):
        db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        db.execute("pragma journal_mode=wal")
        return _Tx(db)

    def set_funding(self, account, cap_usd, balance_usd=None):
        with self._db() as db:
            db.execute("insert or replace into funding values (?,?,?,?)",
                       (account, to_micro(cap_usd, ROUND_FLOOR), None if balance_usd is None else to_micro(balance_usd, ROUND_FLOOR),
                        self.clock() if balance_usd is not None else None))

    def set_cap(self, scope, scope_id, cap_usd):
        if scope not in ("run", "client"):
            raise ValueError("scope must be run or client")
        with self._db() as db:
            db.execute("insert or replace into caps values (?,?,?)", (scope, scope_id, to_micro(cap_usd, ROUND_FLOOR)))

    @staticmethod
    def _committed(db, where, args):
        row = db.execute(f"""select coalesce(sum(case when state in ('reserved','uncertain') then amount_micro
                                                     when state='charged' then actual_micro else 0 end),0)
                             from reservations where {where}""", args).fetchone()
        return row[0]

    def reserve(self, key, account, run_id, client, amount_usd):
        """Reserve or refuse. Returns {"state", "fresh"}. Only fresh=True may dispatch."""
        amount = to_micro(amount_usd)
        if not amount:
            raise ReservationRefused("a dispatch must reserve a positive amount")
        with self._db() as db:
            db.execute("begin immediate")
            try:
                existing = db.execute("select state from reservations where key=?", (key,)).fetchone()
                if existing:
                    db.execute("commit")
                    return {"state": existing[0], "fresh": False}
                fund = db.execute("select cap_micro, balance_micro from funding where account=?", (account,)).fetchone()
                if not fund:
                    raise ReservationRefused("no approved funding cap for this account")
                if fund[1] is None:
                    raise ReservationRefused("balance unknown; estimate only")
                checks = [("funding account", fund[0], "account=?", (account,)),
                          ("balance", fund[1], "account=?", (account,))]
                for scope, scope_id in (("run", run_id), ("client", client)):
                    cap = db.execute("select cap_micro from caps where scope=? and scope_id=?", (scope, scope_id)).fetchone()
                    if not cap:
                        raise ReservationRefused(f"no approved {scope} cap")
                    checks.append((f"{scope} cap", cap[0], "run_id=?" if scope == "run" else "client=?", (scope_id,)))
                for label, cap, where, args in checks:
                    if self._committed(db, where, args) + amount > cap:
                        raise ReservationRefused(f"{label} would be exceeded")
                now = self.clock()
                db.execute("insert into reservations values (?,?,?,?,?,?,?,?,?,?)",
                           (key, account, run_id, client, amount, "reserved", None, now, now, None))
                db.execute("commit")
                return {"state": "reserved", "fresh": True}
            except Exception:
                db.execute("rollback")
                raise

    def _transition(self, key, allowed_from, to, actual_usd=None, note=None):
        with self._db() as db:
            db.execute("begin immediate")
            row = db.execute("select state from reservations where key=?", (key,)).fetchone()
            if not row or row[0] not in allowed_from:
                db.execute("rollback")
                raise ReservationRefused(f"cannot move {key} from {row[0] if row else 'missing'} to {to}")
            db.execute("update reservations set state=?, actual_micro=?, updated_at=?, note=? where key=?",
                       (to, None if actual_usd is None else to_micro(actual_usd), self.clock(), note, key))
            db.execute("commit")

    def settle(self, key, actual_usd):
        """Confirmed provider cost. Reserved or uncertain to charged."""
        self._transition(key, ("reserved", "uncertain"), "charged", actual_usd)

    def mark_uncertain(self, key, note="timeout"):
        """Outcome unknown (timeout, crash). Stays counted. Never retried automatically."""
        self._transition(key, ("reserved",), "uncertain", None, note)

    def release(self, key, note="confirmed not charged"):
        """Only on a confirmed outcome that nothing was spent."""
        self._transition(key, ("reserved", "uncertain"), "released", 0, note)

    def summary(self, account):
        with self._db() as db:
            rows = db.execute("select state, count(*), sum(amount_micro), sum(coalesce(actual_micro,0)) from reservations "
                              "where account=? group by state", (account,)).fetchall()
        return {s: {"count": n, "reserved_usd": a / MICRO, "actual_usd": c / MICRO} for s, n, a, c in rows}


class _Tx:
    def __init__(self, db):
        self.db = db

    def __enter__(self):
        return self.db

    def __exit__(self, *exc):
        self.db.close()
