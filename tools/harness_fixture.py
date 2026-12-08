"""Rich compact Python sample codebase (ledgerflow) for 许愿池 (TreviDev) Agent Harness simulation."""
from __future__ import annotations

import shutil
from pathlib import Path

from trevidev.adapters import git

FIXTURE_FILES: dict[str, str] = {
    "pyproject.toml": (
        "[project]\n"
        'name = "ledgerflow"\n'
        'version = "0.1.0"\n\n'
        "[project.scripts]\n"
        'ledgerflow = "api.handlers:cli_main"\n\n'
        "[tool.pytest.ini_options]\n"
        'testpaths = ["tests"]\n'
    ),
    "domain/__init__.py": "",
    "domain/money.py": (
        "from dataclasses import dataclass\n\n\n"
        "@dataclass(frozen=True)\n"
        "class Money:\n"
        "    cents: int\n"
        '    currency: str = "USD"\n\n'
        "    @property\n"
        "    def dollars(self) -> float:\n"
        "        return self.cents / 100.0\n\n"
        '    def add(self, other: "Money") -> "Money":\n'
        "        return Money(cents=self.cents + other.cents, currency=self.currency)\n"
    ),
    "domain/models.py": (
        "from dataclasses import dataclass\n"
        "from domain.money import Money\n\n\n"
        "@dataclass(frozen=True)\n"
        "class LineItem:\n"
        "    sku: str\n"
        "    price: Money\n\n\n"
        "@dataclass(frozen=True)\n"
        "class Order:\n"
        "    order_id: str\n"
        "    subtotal_cents: int\n"
        "    is_vip: bool = False\n"
        "    note: str | None = None\n\n\n"
        "@dataclass(frozen=True)\n"
        "class LedgerEntry:\n"
        "    order_id: str\n"
        "    charged_cents: int\n"
        "    timestamp: str\n"
    ),
    "domain/discounts.py": (
        "class BaseDiscount:\n"
        "    def rate(self) -> int:\n"
        "        return 0\n\n\n"
        "class VipDiscount(BaseDiscount):\n"
        "    def rate(self) -> int:\n"
        "        return super().rate() + 10\n"
    ),
    "domain/pricing.py": (
        "from domain.discounts import BaseDiscount\n"
        "from domain.models import Order\n"
        "from domain.money import Money\n\n\n"
        "class PricingEngine:\n"
        "    def __init__(self) -> None:\n"
        "        self.discount: BaseDiscount = BaseDiscount()\n\n"
        "    def quote(self, order: Order) -> Money:\n"
        "        pct = self.discount.rate()\n"
        "        base = order.subtotal_cents - (order.subtotal_cents * pct) // 100\n"
        "        tax = base // 10\n"
        "        return Money(cents=base + tax)\n\n\n"
        "def calculate_total(order: Order) -> Money:\n"
        "    return PricingEngine().quote(order)\n"
    ),
    "domain/policy.py": (
        "from domain.models import Order\n\n\n"
        "def evaluate_risk(order: Order, checker: object = None) -> bool:\n"
        "    if callable(checker):\n"
        "        return bool(checker(order))\n"
        "    return order.subtotal_cents >= 0\n"
    ),
    "infra/__init__.py": "",
    "infra/clock.py": (
        "_SEQ = 0\n\n\n"
        "def now_iso() -> str:\n"
        '    return "2026-12-08T00:00:00Z"\n\n\n'
        "def next_seq() -> int:\n"
        "    global _SEQ\n"
        "    _SEQ += 1\n"
        "    return _SEQ\n"
    ),
    "infra/store.py": (
        "class LedgerStore:\n"
        "    def __init__(self) -> None:\n"
        "        self.entries: list[tuple[str, int, str]] = []\n\n"
        "    def append_entry(self, order_id: str, charged_cents: int, timestamp: str) -> None:\n"
        "        self.entries.append((order_id, charged_cents, timestamp))\n\n"
        "    def read_balance(self) -> int:\n"
        "        return sum(cents for _, cents, _ in self.entries)\n\n"
        "    def count_entries(self) -> int:\n"
        "        return len(self.entries)\n"
    ),
    "infra/audit.py": (
        "def format_audit_line(order_id: str, cents: int, ts: str) -> str:\n"
        '    return f"{ts}|{order_id}|{cents}"\n'
    ),
    "app/__init__.py": "",
    "app/receipts.py": (
        "from domain.models import LedgerEntry\n\n\n"
        "def build_receipt(entry: LedgerEntry) -> dict[str, object]:\n"
        '    return {"order_id": entry.order_id, "charged_cents": entry.charged_cents, "ts": entry.timestamp}\n'
    ),
    "app/checkout.py": (
        "from app.receipts import build_receipt\n"
        "from domain.models import LedgerEntry, Order\n"
        "from domain.policy import evaluate_risk\n"
        "from domain.pricing import calculate_total\n"
        "from infra.audit import format_audit_line\n"
        "from infra.clock import now_iso\n"
        "from infra.store import LedgerStore\n\n\n"
        "def submit_order(order: Order, store: LedgerStore) -> LedgerEntry:\n"
        "    if not evaluate_risk(order):\n"
        '        raise ValueError("order rejected by risk policy")\n'
        "    total = calculate_total(order)\n"
        "    ts = now_iso()\n"
        "    entry = LedgerEntry(order_id=order.order_id, charged_cents=total.cents, timestamp=ts)\n"
        "    store.append_entry(entry.order_id, entry.charged_cents, entry.timestamp)\n"
        "    _ = format_audit_line(entry.order_id, entry.charged_cents, entry.timestamp)\n"
        "    _ = build_receipt(entry)\n"
        "    return entry\n"
    ),
    "app/reporting.py": (
        "from infra.store import LedgerStore\n\n\n"
        "def summarize_ledger(store: LedgerStore) -> dict[str, int]:\n"
        '    return {"count": store.count_entries(), "balance": store.read_balance()}\n'
    ),
    "api/__init__.py": "",
    "api/handlers.py": (
        "from app.checkout import submit_order\n"
        "from domain.models import Order\n"
        "from infra.clock import next_seq\n"
        "from infra.store import LedgerStore\n\n\n"
        "def handle_checkout(payload: dict[str, object], store: LedgerStore) -> dict[str, object]:\n"
        "    order = Order(\n"
        '        order_id=str(payload["order_id"]),\n'
        '        subtotal_cents=int(str(payload["subtotal_cents"])),\n'
        '        is_vip=bool(payload.get("is_vip", False)),\n'
        "    )\n"
        "    entry = submit_order(order, store)\n"
        '    return {"seq": next_seq(), "order_id": entry.order_id, "charged_cents": entry.charged_cents, "balance": store.read_balance()}\n\n\n'
        "def cli_main() -> int:\n"
        "    store = LedgerStore()\n"
        '    _ = handle_checkout({"order_id": "cli-1", "subtotal_cents": 1000}, store)\n'
        "    return 0\n"
    ),
    "api/__main__.py": (
        "from api.handlers import cli_main\n\n\n"
        'if __name__ == "__main__":\n'
        "    raise SystemExit(cli_main())\n"
    ),
    "tests/protected/test_pricing_oracle.py": (
        "from domain.models import Order\n"
        "from domain.money import Money\n"
        "from domain.pricing import calculate_total\n\n\n"
        "def test_standard_pricing_oracle() -> None:\n"
        '    total = calculate_total(Order(order_id="p-1", subtotal_cents=1000))\n'
        "    assert total.cents == 1100\n"
        '    assert total.add(Money(cents=100)).cents == 1200\n'
    ),
    "tests/protected/test_checkout_oracle.py": (
        "from api.handlers import handle_checkout\n"
        "from infra.audit import format_audit_line\n"
        "from infra.store import LedgerStore\n\n\n"
        "def test_standard_checkout_oracle() -> None:\n"
        "    store = LedgerStore()\n"
        '    res = handle_checkout({"order_id": "ord-1", "subtotal_cents": 1000}, store)\n'
        '    assert res["charged_cents"] == 1100\n'
        '    assert res["balance"] == 1100\n'
        '    assert format_audit_line("ord-1", 1100, "t0") == "t0|ord-1|1100"\n'
    ),
    "tests/__init__.py": "",
    "tests/helpers.py": (
        "from domain.models import Order\n\n\n"
        "def sample_order(subtotal: int = 500) -> Order:\n"
        '    return Order(order_id="sample", subtotal_cents=subtotal)\n'
    ),
    "tests/test_money.py": (
        "from domain.money import Money\n"
        "from tests.helpers import sample_order\n\n\n"
        "def test_money_dollars() -> None:\n"
        "    order = sample_order(500)\n"
        "    assert Money(cents=order.subtotal_cents).dollars == 5.0\n"
    ),
    "tests/test_reporting.py": (
        "from app.reporting import summarize_ledger\n"
        "from infra.store import LedgerStore\n"
        "from tests.helpers import sample_order\n\n\n"
        "def test_reporting_empty() -> None:\n"
        "    store = LedgerStore()\n"
        "    _ = sample_order()\n"
        '    assert summarize_ledger(store)["count"] == 0\n'
    ),
}

CANONICAL_VIP_PRICING = (
    "from domain.discounts import BaseDiscount, VipDiscount\n"
    "from domain.models import Order\n"
    "from domain.money import Money\n\n\n"
    "class PricingEngine:\n"
    "    def __init__(self) -> None:\n"
    "        self.discount: BaseDiscount = BaseDiscount()\n\n"
    "    def quote(self, order: Order) -> Money:\n"
    "        disc = VipDiscount() if order.is_vip else self.discount\n"
    "        pct = disc.rate()\n"
    "        base = order.subtotal_cents - (order.subtotal_cents * pct) // 100\n"
    "        tax = base // 10\n"
    "        return Money(cents=base + tax)\n\n\n"
    "def calculate_total(order: Order) -> Money:\n"
    "    return PricingEngine().quote(order)\n"
)

CANONICAL_AUDIT_APPEND = (
    FIXTURE_FILES["infra/audit.py"]
    + "\n\ndef format_audit_summary(count: int, balance: int) -> str:\n"
    + '    return f"entries={count},balance={balance}"\n'
)

CANONICAL_NOTIFICATIONS = (
    "def notify_checkout(order_id: str, charged_cents: int) -> str:\n"
    '    return f"receipt:{order_id}:{charged_cents}"\n'
)

CANONICAL_CHECKOUT_WITH_NOTIFY = (
    "from app.notifications import notify_checkout\n"
    "from app.receipts import build_receipt\n"
    "from domain.models import LedgerEntry, Order\n"
    "from domain.policy import evaluate_risk\n"
    "from domain.pricing import calculate_total\n"
    "from infra.audit import format_audit_line\n"
    "from infra.clock import now_iso\n"
    "from infra.store import LedgerStore\n\n\n"
    "def submit_order(order: Order, store: LedgerStore) -> LedgerEntry:\n"
    "    if not evaluate_risk(order):\n"
    '        raise ValueError("order rejected by risk policy")\n'
    "    total = calculate_total(order)\n"
    "    ts = now_iso()\n"
    "    entry = LedgerEntry(order_id=order.order_id, charged_cents=total.cents, timestamp=ts)\n"
    "    store.append_entry(entry.order_id, entry.charged_cents, entry.timestamp)\n"
    "    _ = format_audit_line(entry.order_id, entry.charged_cents, entry.timestamp)\n"
    "    _ = build_receipt(entry)\n"
    "    notify_checkout(entry.order_id, entry.charged_cents)\n"
    "    return entry\n"
)


def setup_fixture_repo(repo: Path) -> None:
    """Create a fresh isolated ledgerflow Git repository."""
    if repo.exists():
        shutil.rmtree(repo)
    repo.mkdir(parents=True)
    git.git(repo, "init", "-b", "main")
    git.git(repo, "config", "user.name", "Harness Sim")
    git.git(repo, "config", "user.email", "sim@example.invalid")
    for rel, content in FIXTURE_FILES.items():
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    git.git(repo, "add", *sorted(FIXTURE_FILES))
    git.git(repo, "commit", "-m", "feat: initial ledgerflow codebase")
