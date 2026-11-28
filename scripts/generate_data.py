"""Generate synthetic UK domestic energy billing and payments data.

Writes one CSV per table, standing in for tables landed from a billing
platform. The script simulates the whole period from --start to a fixed
--horizon, then writes only what had landed by the end of --as-of (default:
yesterday). Rows that exist as of one day never change when you run for a
later day; the later run only adds rows. That makes it safe to "ingest" new
data day by day.

Two kinds of table:
  Snapshot tables (full extract of current state as of --as-of):
    raw_customers      one row per customer
    raw_accounts       one row per account; a customer can have several
    raw_tariffs        one row per tariff (product x fuel)
    raw_tariff_rates   one row per tariff x region x rate period
    raw_agreements     one row per account x fuel x tariff agreement
  Append-only tables (rows are never updated, only added):
    raw_bills          one row per bill (account x monthly billing period)
    raw_bill_lines     one row per bill x fuel x tariff period within the bill
    raw_payments       one row per payment *status change*, so a direct debit
                       appears as 'pending', then 'succeeded' or 'failed'

With --since, append-only tables hold only rows that landed after --since
(an incremental load); snapshot tables are still written in full.

Conventions:
  - Money on bills and bill lines is integer pence. Payments are decimal
    pounds, because they come from a different system.
  - Agreement and tariff rate validity is half-open: [valid_from, valid_to).
    An empty valid_to means open-ended or not yet known. Account closed_at is
    also exclusive (the first day no longer supplied).
  - Billing periods are inclusive: billing_period_start..billing_period_end.
  - Timestamps are UTC, formatted 'YYYY-MM-DD HH:MM:SS'.
  - _loaded_at is when the row landed. Append-only rows land in the 02:00 load
    after they happen; snapshot rows carry the snapshot's load time.
  - IDs (customer, account, agreement, bill, bill line) increase over time.

Deliberate data-quality issues (turn off with --clean; everything else in
the output stays identical):
  - raw_payments: ~0.5% of rows are re-delivered duplicates, landing 1-7 days
    late, sometimes after a newer status for the same payment.
  - raw_payments: ~2% of status values have odd casing or whitespace.
  - raw_agreements: ~1% of agreements overlap the next one by 1-14 days, so a
    date-range join from bill lines to agreements fans out.

Usage:
  python scripts/generate_data.py
  python scripts/generate_data.py --as-of 2026-06-30 --clean
  python scripts/generate_data.py --as-of 2026-11-27 --since 2026-11-26 --out data/landing/2026-11-27
"""

from __future__ import annotations

import argparse
import calendar
import csv
import itertools
import random
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path

VAT_RATE = 0.05  # UK domestic energy

FUELS = ("electricity", "gas")
FUEL_PREFIX = {"electricity": "E", "gas": "G"}

# 14 GB electricity distribution regions (GSP groups), with a price factor.
REGION_FACTORS = {
    "A": 1.00, "B": 0.98, "C": 1.03, "D": 1.05, "E": 0.99, "F": 1.01, "G": 1.02,
    "H": 1.00, "J": 1.04, "K": 1.03, "L": 1.02, "M": 0.97, "N": 1.06, "P": 1.08,
}

# (unit rate p/kWh, standing charge p/day) at price index 1.0.
BASE_RATES = {"electricity": (24.5, 60.0), "gas": (6.2, 31.0)}
TYPICAL_ANNUAL_KWH = {"electricity": 2700, "gas": 11500}

_SEASONAL_WEIGHTS = {
    "electricity": [1.15, 1.05, 1.00, 0.90, 0.85, 0.80, 0.80, 0.82, 0.88, 0.98, 1.10, 1.20],
    "gas": [1.90, 1.70, 1.45, 1.00, 0.60, 0.35, 0.30, 0.30, 0.45, 0.95, 1.40, 1.75],
}
SEASONAL_SHARE = {f: [w / sum(ws) for w in ws] for f, ws in _SEASONAL_WEIGHTS.items()}

PROPERTY_FACTORS = {"flat": 0.65, "terraced": 0.90, "semi_detached": 1.10, "detached": 1.50}
PROPERTY_WEIGHTS = [0.25, 0.30, 0.30, 0.15]

FIRST_NAMES = [
    "Olivia", "Amelia", "Isla", "Ava", "Mia", "Ivy", "Lily", "Freya", "Grace", "Sophia",
    "Oliver", "George", "Noah", "Arthur", "Leo", "Harry", "Oscar", "Jack", "Charlie", "Muhammad",
    "Priya", "Aisha", "Wei", "Tomasz", "Siobhan", "Rhys", "Callum", "Fatima", "Kwame", "Elena",
]
LAST_NAMES = [
    "Smith", "Jones", "Taylor", "Brown", "Williams", "Wilson", "Johnson", "Davies", "Patel", "Robinson",
    "Wright", "Thompson", "Evans", "Walker", "White", "Roberts", "Green", "Hall", "Khan", "Lewis",
    "Harris", "Clarke", "Jackson", "Wood", "Turner", "Martin", "Cooper", "Hill", "Ward", "Morris",
]

DD_FAILURE_REASONS = ["insufficient_funds", "mandate_cancelled", "account_closed"]
PAYER_DELAY_DAYS = {"good": (1, 14), "late": (20, 75), "non_payer": (30, 90)}

COLUMNS = {
    "raw_customers": [
        "customer_id", "first_name", "last_name", "email",
        "priority_services_register", "marketing_opt_in", "created_at", "_loaded_at",
    ],
    "raw_accounts": [
        "account_id", "account_number", "customer_id", "region_code", "fuel_mix", "payment_method",
        "property_type", "opened_at", "closed_at", "created_at", "updated_at", "_loaded_at",
    ],
    "raw_tariffs": [
        "tariff_code", "product_code", "product_name", "fuel_type", "tariff_type",
        "contract_months", "available_from", "available_to", "_loaded_at",
    ],
    "raw_tariff_rates": [
        "tariff_code", "region_code", "valid_from", "valid_to",
        "unit_rate_p_per_kwh", "standing_charge_p_per_day", "_loaded_at",
    ],
    "raw_agreements": [
        "agreement_id", "account_id", "fuel_type", "tariff_code",
        "valid_from", "valid_to", "created_at", "updated_at", "_loaded_at",
    ],
    "raw_bills": [
        "bill_id", "bill_number", "account_id", "billing_period_start", "billing_period_end",
        "issued_at", "due_date", "net_pence", "vat_pence", "total_pence", "_loaded_at",
    ],
    "raw_bill_lines": [
        "bill_line_id", "bill_id", "fuel_type", "tariff_code", "line_start", "line_end",
        "days", "consumption_kwh", "unit_rate_p_per_kwh", "standing_charge_p_per_day",
        "energy_charge_pence", "standing_charge_pence", "line_net_pence", "_loaded_at",
    ],
    "raw_payments": [
        "payment_id", "account_id", "bill_id", "payment_method", "payment_type",
        "amount_gbp", "currency", "status", "failure_reason",
        "created_at", "updated_at", "_loaded_at",
    ],
}


# --------------------------------------------------------------------------- #
# Date and number helpers
# --------------------------------------------------------------------------- #

def add_months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    year, month = d.year + y, m + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def month_start(d: date) -> date:
    return d.replace(day=1)


def month_end(d: date) -> date:
    return d.replace(day=calendar.monthrange(d.year, d.month)[1])


def quarter_start(d: date) -> date:
    return date(d.year, 3 * ((d.month - 1) // 3) + 1, 1)


def half_start(d: date) -> date:
    return date(d.year, 1 if d.month <= 6 else 7, 1)


def end_of_day(d: date) -> datetime:
    return datetime.combine(d, time(23, 59, 59))


def at_time(rng: random.Random, d: date, lo_hour: int = 0, hi_hour: int = 23) -> datetime:
    return datetime.combine(d, time(rng.randint(lo_hour, hi_hour), rng.randint(0, 59), rng.randint(0, 59)))


def next_load(ts: datetime) -> datetime:
    """Rows land in the nightly 02:00 load after they happen."""
    return datetime.combine(ts.date() + timedelta(days=1), time(2, 0))


def fmt_ts(ts: datetime | None) -> str:
    return ts.strftime("%Y-%m-%d %H:%M:%S") if ts else ""


def fmt_date(d: date | None) -> str:
    return d.isoformat() if d else ""


def round_half_up(x: float) -> int:
    """Match SQL ROUND() rather than Python's banker's rounding."""
    return int(x + 0.5) if x >= 0 else -int(-x + 0.5)


# --------------------------------------------------------------------------- #
# Tariffs
# --------------------------------------------------------------------------- #

@dataclass(frozen=True)
class Product:
    code: str
    name: str
    tariff_type: str  # variable | fixed
    contract_months: int | None
    available_from: date
    available_to: date | None  # exclusive
    price_factor: float


RatePeriod = tuple[date, "date | None", float, float]  # valid_from, valid_to, unit, standing


def tariff_code(fuel: str, product: Product) -> str:
    return f"{FUEL_PREFIX[fuel]}-{product.code}"


def build_products(start: date, horizon: date) -> list[Product]:
    """One variable product, plus 12M and 24M fixed products launched each half-year."""
    products = [Product("VAR", "Standard Variable", "variable", None, half_start(start), None, 1.00)]
    h = half_start(start)
    while h <= horizon:
        to = add_months(h, 6)
        label = f"{h.year}H{1 if h.month == 1 else 2}"
        products.append(Product(f"FIX12-{label}", f"Fixed 12 Month ({h:%b %Y})", "fixed", 12, h, to, 0.95))
        products.append(Product(f"FIX24-{label}", f"Fixed 24 Month ({h:%b %Y})", "fixed", 24, h, to, 0.99))
        h = to
    return products


def build_price_index(rng: random.Random, start: date, horizon: date) -> dict[date, float]:
    """A wholesale-style price index that moves each quarter, like the price cap."""
    index, level, q = {}, 1.0, quarter_start(start)
    while q <= horizon:
        index[q] = round(level, 4)
        level = min(max(level * (1 + rng.gauss(0, 0.05)), 0.75), 1.30)
        q = add_months(q, 3)
    return index


def build_rates(products: list[Product], price_index: dict[date, float]) -> dict[tuple[str, str], list[RatePeriod]]:
    """Variable tariffs reprice every quarter; fixed tariffs lock the rate at launch."""
    quarters = sorted(price_index)
    rates: dict[tuple[str, str], list[RatePeriod]] = {}
    for product in products:
        for fuel in FUELS:
            base_unit, base_sc = BASE_RATES[fuel]
            for region, rf in REGION_FACTORS.items():
                periods: list[RatePeriod] = []
                if product.tariff_type == "variable":
                    for i, q in enumerate(quarters):
                        idx = price_index[q]
                        valid_to = quarters[i + 1] if i + 1 < len(quarters) else None
                        periods.append((
                            q, valid_to,
                            round(base_unit * rf * idx * product.price_factor, 2),
                            round(base_sc * rf * (0.5 + 0.5 * idx), 2),  # standing charges move less
                        ))
                else:
                    idx = price_index[quarter_start(product.available_from)]
                    periods.append((
                        product.available_from, None,
                        round(base_unit * rf * idx * product.price_factor, 2),
                        round(base_sc * rf * (0.5 + 0.5 * idx), 2),
                    ))
                rates[(tariff_code(fuel, product), region)] = periods
    return rates


def rate_on(rates: dict, code: str, region: str, d: date) -> tuple[float, float]:
    for valid_from, valid_to, unit, standing in rates[(code, region)]:
        if valid_from <= d and (valid_to is None or d < valid_to):
            return unit, standing
    raise ValueError(f"No rate for {code} in region {region} on {d}")


# --------------------------------------------------------------------------- #
# Customers and accounts
# --------------------------------------------------------------------------- #

@dataclass
class Account:
    account_id: int
    customer_id: int
    region: str
    fuels: tuple[str, ...]
    payment_method: str  # direct_debit | pay_on_receipt
    property_type: str
    opened_at: date
    closed_at: date | None  # exclusive
    created_at: datetime
    annual_kwh: dict[str, float]
    payer_profile: str  # good | late | non_payer; drives pay-on-receipt behaviour, not written out
    closed_ts: datetime | None = None  # when the closure was recorded

    @property
    def account_number(self) -> str:
        # Odd multiplier mod 2^32 is a bijection, so account numbers are unique.
        return f"A-{(self.account_id * 2654435761) % 2**32:08X}"


@dataclass
class Customer:
    customer_id: int
    first_name: str
    last_name: str
    priority_services_register: bool
    marketing_opt_in: bool
    accounts: list[Account] = field(default_factory=list)

    @property
    def created_at(self) -> datetime:
        return min(a.created_at for a in self.accounts)

    @property
    def email(self) -> str:
        return f"{self.first_name}.{self.last_name}.{self.customer_id}@example.com".lower()


def make_account(rng: random.Random, customer_id: int, opened: date, horizon: date) -> Account:
    property_type = rng.choices(list(PROPERTY_FACTORS), PROPERTY_WEIGHTS)[0]
    fuels = FUELS if rng.random() < 0.70 else ("electricity",)
    closed = None
    if rng.random() < 0.12:
        candidate = opened + timedelta(days=rng.randint(90, 900))
        closed = candidate if candidate <= horizon else None
    return Account(
        account_id=0,  # assigned later, in order of creation
        customer_id=customer_id,
        region=rng.choice(list(REGION_FACTORS)),
        fuels=fuels,
        payment_method="direct_debit" if rng.random() < 0.78 else "pay_on_receipt",
        property_type=property_type,
        opened_at=opened,
        closed_at=closed,
        created_at=at_time(rng, opened - timedelta(days=rng.randint(7, 30)), 7, 22),
        annual_kwh={
            f: TYPICAL_ANNUAL_KWH[f] * PROPERTY_FACTORS[property_type] * rng.lognormvariate(0, 0.25)
            for f in fuels
        },
        payer_profile=rng.choices(["good", "late", "non_payer"], [0.82, 0.13, 0.05])[0],
    )


def build_customers(rng: random.Random, n_accounts: int, start: date, horizon: date) -> list[Customer]:
    """Most customers have one account. Others moved home (old account closes the day
    the new one opens) or hold two at once (a landlord or second home)."""
    last_open = horizon - timedelta(days=45)
    span = (last_open - start).days
    customers: list[Customer] = []
    n_made = 0
    while n_made < n_accounts:
        customer = Customer(
            customer_id=0,
            first_name=rng.choice(FIRST_NAMES),
            last_name=rng.choice(LAST_NAMES),
            priority_services_register=rng.random() < 0.08,
            marketing_opt_in=rng.random() < 0.40,
        )
        k = min(rng.choices([1, 2, 3], [0.80, 0.15, 0.05])[0], n_accounts - n_made)
        for _ in range(k):
            opened = start + timedelta(days=rng.randint(0, span))
            prev = customer.accounts[-1] if customer.accounts else None
            if prev and rng.random() < 0.6:  # moved home
                move = prev.closed_at or prev.opened_at + timedelta(days=rng.randint(180, 700))
                if move <= last_open:
                    prev.closed_at = move
                    opened = move
            customer.accounts.append(make_account(rng, 0, opened, horizon))
        customers.append(customer)
        n_made += k

    # Number customers and accounts in the order they were created.
    customers.sort(key=lambda c: c.created_at)
    for customer_id, customer in enumerate(customers, start=1):
        customer.customer_id = customer_id
        for acct in customer.accounts:
            acct.customer_id = customer_id
    accounts = sorted((a for c in customers for a in c.accounts), key=lambda a: a.created_at)
    for account_id, acct in enumerate(accounts, start=1):
        acct.account_id = account_id
        if acct.closed_at:
            acct.closed_ts = at_time(rng, acct.closed_at, 9, 17)
    return customers


# --------------------------------------------------------------------------- #
# Agreements
# --------------------------------------------------------------------------- #

@dataclass
class Segment:
    product: Product
    valid_from: date
    valid_to: date | None  # exclusive
    end_reason: str | None  # contract_end | switch | closure | None (open-ended)


def pick_fixed(rng: random.Random, products: list[Product], d: date) -> Product:
    months = 12 if rng.random() < 0.8 else 24
    for p in products:
        if p.contract_months == months and p.available_from <= d < p.available_to:
            return p
    raise ValueError(f"No {months}M fixed product on sale on {d}")


def build_segments(rng: random.Random, acct: Account, products: list[Product], horizon: date) -> list[Segment]:
    """The account's true tariff history. Fixed contracts end, then renew or roll to variable."""
    variable = products[0]
    segments: list[Segment] = []
    cur = acct.opened_at
    product = pick_fixed(rng, products, cur) if rng.random() < 0.7 else variable
    while True:
        if product.contract_months:
            planned = add_months(cur, product.contract_months)
        else:
            planned = cur + timedelta(days=rng.randint(180, 540)) if rng.random() < 0.35 else None
        if acct.closed_at and (planned is None or planned >= acct.closed_at):
            segments.append(Segment(product, cur, acct.closed_at, "closure"))
            break
        if planned is None or planned > horizon:
            if product.contract_months:
                segments.append(Segment(product, cur, planned, "contract_end"))
            else:
                segments.append(Segment(product, cur, None, None))
            break
        segments.append(Segment(product, cur, planned, "contract_end" if product.contract_months else "switch"))
        cur = planned
        if product.contract_months:
            product = pick_fixed(rng, products, cur) if rng.random() < 0.55 else variable
        else:
            product = pick_fixed(rng, products, cur)
    return segments


def build_agreements(
    rng: random.Random, quirk_rng: random.Random, acct: Account, segments: list[Segment], clean: bool,
) -> list[dict]:
    """Agreement records, with when each valid_to became known (so snapshots can hide it)."""
    records = []
    for fuel in acct.fuels:
        created = [
            acct.created_at + timedelta(minutes=rng.randint(1, 30)) if i == 0
            else at_time(rng, s.valid_from - timedelta(days=rng.randint(7, 30)), 8, 20)
            for i, s in enumerate(segments)
        ]
        for i, s in enumerate(segments):
            valid_to = s.valid_to
            if s.end_reason in ("contract_end", "switch") and i < len(segments) - 1:
                if quirk_rng.random() < 0.01 and not clean:
                    valid_to += timedelta(days=quirk_rng.randint(1, 14))
            known_at = {
                "closure": acct.closed_ts,
                "contract_end": created[i],  # a fixed end date is known at sign-up
                "switch": created[i + 1] if i + 1 < len(created) else None,
                None: None,
            }[s.end_reason]
            records.append({
                "account_id": acct.account_id,
                "fuel_type": fuel,
                "tariff_code": tariff_code(fuel, s.product),
                "valid_from": s.valid_from,
                "valid_to": valid_to,
                "created": created[i],
                "known_at": known_at,
            })
    return records


# --------------------------------------------------------------------------- #
# Bills
# --------------------------------------------------------------------------- #

@dataclass
class Bill:
    key: tuple[int, int]  # (account_id, sequence); replaced by a time-ordered bill_id later
    issued_at: datetime
    total_pence: int


def build_bills(
    rng: random.Random, acct: Account, segments: list[Segment], rates: dict, horizon: date,
) -> tuple[list[Bill], list[dict], list[dict]]:
    """Monthly bills in arrears, one line per fuel per tariff period in the billing period."""
    bills, bill_rows, line_rows = [], [], []
    last_day = acct.closed_at - timedelta(days=1) if acct.closed_at else horizon
    m = month_start(acct.opened_at)
    while m <= last_day:
        period_start, period_end = max(m, acct.opened_at), min(month_end(m), last_day)
        issued = at_time(rng, period_end + timedelta(days=rng.randint(2, 6)), 6, 20)
        if issued.date() > horizon:
            break
        key = (acct.account_id, len(bills))
        loaded = fmt_ts(next_load(issued))
        days_in_month = calendar.monthrange(m.year, m.month)[1]
        lines = []
        for fuel in acct.fuels:
            for s in segments:
                line_start = max(period_start, s.valid_from)
                line_end = min(period_end, s.valid_to - timedelta(days=1)) if s.valid_to else period_end
                if line_start > line_end:
                    continue
                days = (line_end - line_start).days + 1
                code = tariff_code(fuel, s.product)
                unit, standing = rate_on(rates, code, acct.region, line_start)
                kwh = round(
                    acct.annual_kwh[fuel] * SEASONAL_SHARE[fuel][m.month - 1]
                    * days / days_in_month * rng.lognormvariate(0, 0.12),
                    1,
                )
                energy = round_half_up(kwh * unit)
                standing_pence = round_half_up(days * standing)
                lines.append({
                    "bill_id": key,
                    "fuel_type": fuel,
                    "tariff_code": code,
                    "line_start": fmt_date(line_start),
                    "line_end": fmt_date(line_end),
                    "days": days,
                    "consumption_kwh": f"{kwh:.1f}",
                    "unit_rate_p_per_kwh": f"{unit:.2f}",
                    "standing_charge_p_per_day": f"{standing:.2f}",
                    "energy_charge_pence": energy,
                    "standing_charge_pence": standing_pence,
                    "line_net_pence": energy + standing_pence,
                    "_loaded_at": loaded,
                })
        net = sum(line["line_net_pence"] for line in lines)
        vat = round_half_up(net * VAT_RATE)
        bill_rows.append({
            "bill_id": key,
            "account_id": acct.account_id,
            "billing_period_start": fmt_date(period_start),
            "billing_period_end": fmt_date(period_end),
            "issued_at": fmt_ts(issued),
            "due_date": fmt_date(issued.date() + timedelta(days=14)),
            "net_pence": net,
            "vat_pence": vat,
            "total_pence": net + vat,
            "_loaded_at": loaded,
        })
        line_rows.extend(lines)
        bills.append(Bill(key, issued, net + vat))
        m = add_months(m, 1)
    return bills, bill_rows, line_rows


# --------------------------------------------------------------------------- #
# Payments
# --------------------------------------------------------------------------- #

class PaymentLog:
    """Collects payment status-change rows, dropping any after the simulation horizon."""

    def __init__(self, rng: random.Random, horizon: date):
        self.rng = rng
        self.horizon_end = end_of_day(horizon)
        self.rows: list[dict] = []

    def new(self, acct: Account, method: str, payment_type: str, pence: int,
            created: datetime, bill_key: tuple | str = "") -> dict:
        return {
            "payment_id": f"pmt_{self.rng.getrandbits(48):012x}",
            "account_id": acct.account_id,
            "bill_id": bill_key,
            "payment_method": method,
            "payment_type": payment_type,
            "amount_gbp": f"{pence / 100:.2f}",
            "currency": "GBP",
            "created_at": fmt_ts(created),
        }

    def emit(self, payment: dict, status: str, updated_at: datetime, failure_reason: str = "") -> None:
        if updated_at > self.horizon_end:
            return
        self.rows.append({
            **payment,
            "status": status,
            "failure_reason": failure_reason,
            "updated_at": fmt_ts(updated_at),
            "_loaded_at": fmt_ts(next_load(updated_at)),
        })


def active_product(segments: list[Segment], d: date) -> Product:
    for s in segments:
        if s.valid_from <= d and (s.valid_to is None or d < s.valid_to):
            return s.product
    return segments[-1].product


def build_payments(
    rng: random.Random, acct: Account, segments: list[Segment], rates: dict,
    bills: list[Bill], horizon: date, log: PaymentLog,
) -> list[tuple[datetime, int]]:
    """Returns the account's ledger of settled money: (settled_at, +payment / -refund pence)."""
    ledger: list[tuple[datetime, int]] = []

    def balance(at: datetime) -> int:
        paid = sum(p for t, p in ledger if t < at)
        billed = sum(b.total_pence for b in bills if b.issued_at < at)
        return paid - billed

    if acct.payment_method == "direct_debit":
        def collect(created: datetime, pence: int) -> bool:
            payment = log.new(acct, "direct_debit", "payment", pence, created)
            log.emit(payment, "pending", created)
            settled = created + timedelta(days=3)  # BACS
            if rng.random() < 0.03:
                log.emit(payment, "failed", settled, rng.choice(DD_FAILURE_REASONS))
                return False
            log.emit(payment, "succeeded", settled)
            ledger.append((settled, pence))
            return True

        dd_day = rng.randint(1, 28)
        first = acct.opened_at + timedelta(days=10)
        d = first.replace(day=dd_day)
        if d < first:
            d = add_months(d, 1)
        stop = acct.closed_at or horizon + timedelta(days=1)
        amount, next_review = 0, d
        while d < stop:
            if d >= next_review:
                # Annual review: estimated annual cost, plus or minus a twelfth of the balance.
                annual = 0.0
                for fuel in acct.fuels:
                    unit, standing = rate_on(rates, tariff_code(fuel, active_product(segments, d)), acct.region, d)
                    annual += acct.annual_kwh[fuel] * unit + 365 * standing
                monthly = annual * (1 + VAT_RATE) / 12 - balance(datetime.combine(d, time())) / 12
                amount = max(round_half_up(monthly / 100) * 100, 500)  # whole pounds, at least £5
                next_review = add_months(d, 12)
            created = datetime.combine(d, time(rng.randint(5, 7), rng.randint(0, 59)))
            if not collect(created, amount) and rng.random() < 0.7:
                collect(created + timedelta(days=5), amount)  # retry
            d = add_months(d, 1)
    else:
        for bill in bills:
            if acct.payer_profile == "non_payer" and rng.random() > 0.3:
                continue
            lo, hi = PAYER_DELAY_DAYS[acct.payer_profile]
            created = at_time(rng, bill.issued_at.date() + timedelta(days=rng.randint(lo, hi)), 8, 22)
            pence = bill.total_pence
            if rng.random() < 0.05:
                pence = round_half_up(pence * rng.uniform(0.5, 0.9))  # part payment
            method = "card" if rng.random() < 0.7 else "bank_transfer"
            if method == "card" and rng.random() < 0.02:
                declined = log.new(acct, "card", "payment", pence, created, bill.key)
                log.emit(declined, "failed", created, "card_declined")
                created += timedelta(days=1)
            payment = log.new(acct, method, "payment", pence, created, bill.key)
            log.emit(payment, "succeeded", created)
            ledger.append((created, pence))

    if acct.closed_at:
        # Final settlement after the final bill: refund credit, or sometimes collect debt.
        settle_at = datetime.combine(acct.closed_at + timedelta(days=21), time(12))
        bal = balance(settle_at)
        if bal > 100 and rng.random() < 0.95:
            created = at_time(rng, settle_at.date() + timedelta(days=rng.randint(0, 10)), 9, 17)
            refund = log.new(acct, "bank_transfer", "refund", bal, created)
            log.emit(refund, "pending", created)
            log.emit(refund, "succeeded", created + timedelta(days=2))
            ledger.append((created + timedelta(days=2), -bal))
        elif bal < -100 and rng.random() < 0.5:
            created = at_time(rng, settle_at.date() + timedelta(days=rng.randint(0, 30)), 8, 22)
            payment = log.new(acct, "card", "payment", -bal, created)
            log.emit(payment, "succeeded", created)
            ledger.append((created, -bal))

    return ledger


def messy_status(rng: random.Random, status: str) -> str:
    return rng.choice([status.upper(), status.title(), f" {status}", f"{status} "])


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #

def write_csv(out_dir: Path, table: str, rows: list[dict]) -> None:
    with open(out_dir / f"{table}.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS[table], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--accounts", type=int, default=2500,
                        help="accounts opened between --start and --horizon (default 2500)")
    parser.add_argument("--start", type=date.fromisoformat, default=date(2024, 1, 1),
                        help="first day of the simulation (default 2024-01-01)")
    parser.add_argument("--horizon", type=date.fromisoformat, default=date(2027, 12, 31),
                        help="last day simulated; keep it fixed so runs on different days agree")
    parser.add_argument("--as-of", type=date.fromisoformat, default=date.today() - timedelta(days=1),
                        help="write data as it stood at the end of this day (default yesterday)")
    parser.add_argument("--since", type=date.fromisoformat,
                        help="for append-only tables, write only rows that landed after this day")
    parser.add_argument("--seed", type=int, default=42, help="random seed (default 42)")
    parser.add_argument("--out", type=Path, default=Path("data/raw"), help="output directory")
    parser.add_argument("--clean", action="store_true", help="skip the deliberate data-quality issues")
    args = parser.parse_args(argv)
    if not args.start + timedelta(days=120) <= args.as_of <= args.horizon:
        parser.error("--as-of must be at least 120 days after --start and no later than --horizon")
    if args.since and args.since >= args.as_of:
        parser.error("--since must be before --as-of")
    return args


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    rng = random.Random(args.seed)
    quirk_rng = random.Random(args.seed + 1)  # separate stream, so --clean changes nothing else

    # 1. Simulate everything up to the horizon. Nothing here depends on --as-of.
    products = build_products(args.start, args.horizon)
    rates = build_rates(products, build_price_index(rng, half_start(args.start), args.horizon))
    customers = build_customers(rng, args.accounts, args.start, args.horizon)
    accounts = sorted((a for c in customers for a in c.accounts), key=lambda a: a.account_id)

    log = PaymentLog(rng, args.horizon)
    agreements, bill_rows, line_rows, bills_by_account, ledgers = [], [], [], {}, {}
    for acct in accounts:
        segments = build_segments(rng, acct, products, args.horizon)
        agreements.extend(build_agreements(rng, quirk_rng, acct, segments, args.clean))
        bills, acct_bill_rows, acct_line_rows = build_bills(rng, acct, segments, rates, args.horizon)
        bill_rows.extend(acct_bill_rows)
        line_rows.extend(acct_line_rows)
        bills_by_account[acct.account_id] = bills
        ledgers[acct.account_id] = build_payments(rng, acct, segments, rates, bills, args.horizon, log)

    # Time-ordered IDs, like a real system's sequences.
    bill_rows.sort(key=lambda r: (r["issued_at"], r["account_id"]))
    bill_ids = {r["bill_id"]: i for i, r in enumerate(bill_rows, start=1)}
    for r in bill_rows:
        r["bill_id"] = bill_ids[r["bill_id"]]
        r["bill_number"] = f"BL-{r['bill_id']:07d}"
    for r in line_rows:
        r["bill_id"] = bill_ids[r["bill_id"]]
    line_rows.sort(key=lambda r: (r["bill_id"], r["fuel_type"], r["line_start"]))
    for i, r in enumerate(line_rows, start=1):
        r["bill_line_id"] = i
    agreements.sort(key=lambda r: (r["created"], r["account_id"], r["fuel_type"]))
    for i, r in enumerate(agreements, start=1):
        r["agreement_id"] = i

    payments = log.rows
    for r in payments:
        if r["bill_id"]:
            r["bill_id"] = bill_ids[r["bill_id"]]
    if not args.clean:
        for r in payments:
            if quirk_rng.random() < 0.02:
                r["status"] = messy_status(quirk_rng, r["status"])
        duplicates = [dict(r) for r in payments if quirk_rng.random() < 0.005]
        for r in duplicates:
            # Re-delivered 1-7 days late, so a stale 'pending' can land after the newer
            # 'succeeded'. Order by updated_at, not _loaded_at, to get the latest status.
            delay = timedelta(days=quirk_rng.randint(1, 7))
            r["_loaded_at"] = fmt_ts(datetime.fromisoformat(r["_loaded_at"]) + delay)
        payments += duplicates
    payments.sort(key=lambda r: (r["_loaded_at"], r["updated_at"], r["payment_id"]))

    # 2. Cut the output at --as-of (and --since for append-only tables).
    as_of_end = end_of_day(args.as_of)
    snapshot_loaded = fmt_ts(next_load(as_of_end))
    floor = fmt_ts(next_load(end_of_day(args.since))) if args.since else ""

    def landed(row: dict) -> bool:
        return floor < row["_loaded_at"] <= snapshot_loaded

    def known(ts: datetime | None) -> bool:
        return ts is not None and ts <= as_of_end

    tables: dict[str, list[dict]] = {}
    tables["raw_customers"] = [
        {
            "customer_id": c.customer_id,
            "first_name": c.first_name,
            "last_name": c.last_name,
            "email": c.email,
            "priority_services_register": str(c.priority_services_register).lower(),
            "marketing_opt_in": str(c.marketing_opt_in).lower(),
            "created_at": fmt_ts(c.created_at),
            "_loaded_at": snapshot_loaded,
        }
        for c in customers if known(c.created_at)
    ]
    tables["raw_accounts"] = [
        {
            "account_id": a.account_id,
            "account_number": a.account_number,
            "customer_id": a.customer_id,
            "region_code": a.region,
            "fuel_mix": "dual_fuel" if len(a.fuels) == 2 else "electricity_only",
            "payment_method": a.payment_method,
            "property_type": a.property_type,
            "opened_at": fmt_date(a.opened_at),
            "closed_at": fmt_date(a.closed_at) if known(a.closed_ts) else "",
            "created_at": fmt_ts(a.created_at),
            "updated_at": fmt_ts(a.closed_ts if known(a.closed_ts) else a.created_at),
            "_loaded_at": snapshot_loaded,
        }
        for a in accounts if known(a.created_at)
    ]
    tables["raw_tariffs"] = [
        {
            "tariff_code": tariff_code(fuel, p),
            "product_code": p.code,
            "product_name": p.name,
            "fuel_type": fuel,
            "tariff_type": p.tariff_type,
            "contract_months": p.contract_months or "",
            "available_from": fmt_date(p.available_from),
            "available_to": fmt_date(p.available_to),
            "_loaded_at": snapshot_loaded,
        }
        for p in products for fuel in FUELS
        if known(datetime.combine(p.available_from - timedelta(days=30), time()))  # launched a month ahead
    ]
    tables["raw_tariff_rates"] = [
        {
            "tariff_code": code,
            "region_code": region,
            "valid_from": fmt_date(valid_from),
            # A quarter's end is known once the next quarter's rate is published, a week ahead.
            "valid_to": fmt_date(valid_to) if valid_to and known(
                datetime.combine(valid_to - timedelta(days=7), time())) else "",
            "unit_rate_p_per_kwh": f"{unit:.2f}",
            "standing_charge_p_per_day": f"{standing:.2f}",
            "_loaded_at": snapshot_loaded,
        }
        for (code, region), periods in sorted(rates.items())
        for valid_from, valid_to, unit, standing in periods
        if known(datetime.combine(valid_from - timedelta(days=7), time()))
    ]
    tables["raw_agreements"] = [
        {
            "agreement_id": r["agreement_id"],
            "account_id": r["account_id"],
            "fuel_type": r["fuel_type"],
            "tariff_code": r["tariff_code"],
            "valid_from": fmt_date(r["valid_from"]),
            "valid_to": fmt_date(r["valid_to"]) if known(r["known_at"]) else "",
            "created_at": fmt_ts(r["created"]),
            "updated_at": fmt_ts(max(r["created"], r["known_at"]) if known(r["known_at"]) else r["created"]),
            "_loaded_at": snapshot_loaded,
        }
        for r in agreements if known(r["created"])
    ]
    tables["raw_bills"] = [r for r in bill_rows if landed(r)]
    tables["raw_bill_lines"] = [r for r in line_rows if landed(r)]
    tables["raw_payments"] = [r for r in payments if landed(r)]

    args.out.mkdir(parents=True, exist_ok=True)
    for table, rows in tables.items():
        write_csv(args.out, table, rows)

    # 3. Summary, as of --as-of.
    live = [a for a in accounts if known(a.created_at)]
    billed = {a.account_id: sum(b.total_pence for b in bills_by_account[a.account_id] if b.issued_at <= as_of_end)
              for a in live}
    settled = {a.account_id: sum(p for t, p in ledgers[a.account_id] if t <= as_of_end) for a in live}
    in_debt = sum(settled[i] - billed[i] < -100 for i in billed)
    window = f"rows landed after {args.since}" if args.since else "full history"
    print(f"Wrote {len(tables)} tables to {args.out}/ as of {args.as_of} ({window}; seed {args.seed}; "
          f"{'clean' if args.clean else 'with data-quality issues'})")
    for table, rows in tables.items():
        print(f"  {table:<18} {len(rows):>8,} rows")
    print(f"  billed £{sum(billed.values()) / 100:,.0f}, settled £{sum(settled.values()) / 100:,.0f}, "
          f"{in_debt:,} of {len(live):,} accounts in debt")


if __name__ == "__main__":
    main()
