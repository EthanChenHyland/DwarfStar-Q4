"""Synthetic projects for M6's agent measurements (no real code, no real data).

inventory  a small package: models, pricing, orders, reports, plus 4 test modules. Two bugs: the bulk discount starts at
           11 items instead of 10, and cancelling an order does not return its reserved stock. Follow-up: a coupon.
ledger     an event-sourced ledger with snapshots and a balance cache. Three interacting bugs: replay after a snapshot
           re-applies the snapshot's last event (events_after uses >=), a snapshot aliases the live balances instead of
           copying them, and recording an event leaves the cached balance stale. test_rebuild_matches_live only passes
           once BOTH the replay and the aliasing bugs are fixed.
"""

INVENTORY = {
    "inventory/__init__.py": '"""A tiny inventory and ordering package."""\n',
    "inventory/models.py": '''from dataclasses import dataclass, field


@dataclass
class Item:
    sku: str
    name: str
    unit_price_cents: int
    stock: int = 0
    reorder_level: int = 5


@dataclass
class Warehouse:
    items: dict = field(default_factory=dict)

    def add(self, item: Item) -> None:
        if item.sku in self.items:
            raise ValueError(f"duplicate sku {item.sku}")
        self.items[item.sku] = item

    def get(self, sku: str) -> Item:
        try:
            return self.items[sku]
        except KeyError:
            raise KeyError(f"unknown sku {sku}") from None
''',
    "inventory/pricing.py": '''BULK_THRESHOLD = 10
BULK_DISCOUNT_PERCENT = 10
TAX_PERCENT = 8


def line_total_cents(unit_price_cents: int, quantity: int) -> int:
    """Price of one order line before tax: quantity times unit price, with the bulk discount from BULK_THRESHOLD items."""
    if quantity <= 0:
        raise ValueError("quantity must be positive")
    total = unit_price_cents * quantity
    if quantity > BULK_THRESHOLD:
        total -= total * BULK_DISCOUNT_PERCENT // 100
    return total


def with_tax_cents(amount_cents: int) -> int:
    """Amount plus tax, rounded half up to the cent."""
    return amount_cents + (amount_cents * TAX_PERCENT + 50) // 100
''',
    "inventory/orders.py": '''from dataclasses import dataclass, field

from .pricing import line_total_cents, with_tax_cents


@dataclass
class Order:
    number: int
    lines: list = field(default_factory=list)  # (sku, quantity)
    status: str = "open"


class OrderBook:
    def __init__(self, warehouse):
        self.warehouse = warehouse
        self.orders = {}
        self._next = 1

    def place(self, lines) -> Order:
        """Reserve stock for every line, or nothing if any line cannot be filled."""
        for sku, quantity in lines:
            if self.warehouse.get(sku).stock < quantity:
                raise ValueError(f"not enough {sku}")
        for sku, quantity in lines:
            self.warehouse.get(sku).stock -= quantity
        order = Order(self._next, list(lines))
        self.orders[order.number] = order
        self._next += 1
        return order

    def cancel(self, number: int) -> None:
        order = self.orders[number]
        if order.status != "open":
            raise ValueError("only open orders can be cancelled")
        order.status = "cancelled"

    def total_cents(self, number: int) -> int:
        order = self.orders[number]
        subtotal = sum(line_total_cents(self.warehouse.get(sku).unit_price_cents, quantity) for sku, quantity in order.lines)
        return with_tax_cents(subtotal)
''',
    "inventory/reports.py": '''def low_stock(warehouse) -> list:
    """SKUs at or below their reorder level, sorted."""
    return sorted(sku for sku, item in warehouse.items.items() if item.stock <= item.reorder_level)


def stock_value_cents(warehouse) -> int:
    return sum(item.unit_price_cents * item.stock for item in warehouse.items.values())
''',
    "tests/__init__.py": "",
    "tests/helpers.py": '''from inventory.models import Item, Warehouse


def warehouse():
    w = Warehouse()
    w.add(Item("A1", "bolt", 125, stock=40, reorder_level=10))
    w.add(Item("B2", "nut", 40, stock=8, reorder_level=8))
    w.add(Item("C3", "washer", 15, stock=100))
    return w
''',
    "tests/test_models.py": '''import unittest

from inventory.models import Item
from tests.helpers import warehouse


class ModelTests(unittest.TestCase):
    def test_duplicate_sku(self):
        with self.assertRaises(ValueError):
            warehouse().add(Item("A1", "dup", 1))

    def test_unknown_sku(self):
        with self.assertRaises(KeyError):
            warehouse().get("ZZ")
''',
    "tests/test_pricing.py": '''import unittest

from inventory.pricing import line_total_cents, with_tax_cents


class PricingTests(unittest.TestCase):
    def test_no_discount_below_threshold(self):
        self.assertEqual(line_total_cents(100, 9), 900)

    def test_discount_at_threshold(self):
        self.assertEqual(line_total_cents(100, 10), 900)

    def test_tax_rounds_half_up(self):
        self.assertEqual(with_tax_cents(1000), 1080)
        self.assertEqual(with_tax_cents(1006), 1086)
''',
    "tests/test_orders.py": '''import unittest

from inventory.orders import OrderBook
from tests.helpers import warehouse


class OrderTests(unittest.TestCase):
    def test_place_reserves_stock(self):
        book = OrderBook(warehouse())
        book.place([("A1", 5), ("C3", 10)])
        self.assertEqual(book.warehouse.get("A1").stock, 35)

    def test_place_is_all_or_nothing(self):
        book = OrderBook(warehouse())
        with self.assertRaises(ValueError):
            book.place([("A1", 5), ("B2", 99)])
        self.assertEqual(book.warehouse.get("A1").stock, 40)

    def test_cancel_returns_stock(self):
        book = OrderBook(warehouse())
        order = book.place([("B2", 3)])
        book.cancel(order.number)
        self.assertEqual(book.warehouse.get("B2").stock, 8)
        with self.assertRaises(ValueError):
            book.cancel(order.number)

    def test_total_with_bulk_discount_and_tax(self):
        book = OrderBook(warehouse())
        order = book.place([("A1", 10)])
        self.assertEqual(book.total_cents(order.number), 1215)
''',
    "tests/test_reports.py": '''import unittest

from inventory.reports import low_stock, stock_value_cents
from tests.helpers import warehouse


class ReportTests(unittest.TestCase):
    def test_low_stock(self):
        self.assertEqual(low_stock(warehouse()), ["B2"])

    def test_stock_value(self):
        self.assertEqual(stock_value_cents(warehouse()), 125 * 40 + 40 * 8 + 15 * 100)
''',
}
INVENTORY_TURNS = [
    "The test suite of this project is failing (run it with `python3 -m unittest discover -s tests -t .`). Find the bugs, fix them in the "
    "package (not the tests), and verify that every test passes.",
    "Add coupon support: OrderBook.total_cents(number, coupon=None) where coupon 'SAVE5' takes 5% off the subtotal after bulk discounts "
    "and before tax (round down to the cent), and any other coupon raises ValueError. Add tests for both, and make sure everything passes.",
]

LEDGER = {
    "ledger/__init__.py": '"""An event-sourced ledger with snapshots."""\n',
    "ledger/events.py": '''from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Event:
    seq: int
    kind: str  # "deposit", "withdraw" or "transfer"
    account: str
    amount: int  # cents, positive
    to: str | None = None  # the receiving account of a transfer
''',
    "ledger/store.py": '''from .events import Event


class EventStore:
    """Append-only events, numbered from 1 in the order they were recorded."""

    def __init__(self):
        self._events = []

    def append(self, kind, account, amount, to=None) -> Event:
        event = Event(len(self._events) + 1, kind, account, amount, to)
        self._events.append(event)
        return event

    def events_after(self, seq: int) -> list:
        """The events recorded after event number `seq`, in order."""
        return [e for e in self._events if e.seq >= seq]

    def all(self) -> list:
        return list(self._events)
''',
    "ledger/state.py": '''class Balances:
    def __init__(self, balances=None):
        self.balances = balances if balances is not None else {}

    def apply(self, event) -> None:
        if event.amount <= 0:
            raise ValueError("amounts are positive")
        if event.kind == "deposit":
            self.balances[event.account] = self.balances.get(event.account, 0) + event.amount
        elif event.kind == "withdraw":
            if self.balances.get(event.account, 0) < event.amount:
                raise ValueError("insufficient funds")
            self.balances[event.account] -= event.amount
        elif event.kind == "transfer":
            if self.balances.get(event.account, 0) < event.amount:
                raise ValueError("insufficient funds")
            self.balances[event.account] -= event.amount
            self.balances[event.to] = self.balances.get(event.to, 0) + event.amount
        else:
            raise ValueError(f"unknown event kind {event.kind}")

    def balance(self, account) -> int:
        return self.balances.get(account, 0)
''',
    "ledger/snapshots.py": '''class Snapshots:
    """Point-in-time copies of the balances, each tagged with the last event it includes."""

    def __init__(self):
        self._taken = []

    def take(self, state, upto_seq: int) -> None:
        self._taken.append((upto_seq, state.balances))

    def latest(self):
        """(upto_seq, balances) of the newest snapshot, or (0, {}) when there is none."""
        return self._taken[-1] if self._taken else (0, {})
''',
    "ledger/service.py": '''from .snapshots import Snapshots
from .state import Balances
from .store import EventStore


class LedgerService:
    def __init__(self):
        self.store = EventStore()
        self.state = Balances()
        self.snapshots = Snapshots()
        self._cache = {}

    def record(self, kind, account, amount, to=None):
        event = self.store.append(kind, account, amount, to)
        try:
            self.state.apply(event)
        except ValueError:
            self.store._events.pop()  # a rejected event is not kept
            raise
        return event

    def balance(self, account) -> int:
        if account not in self._cache:
            self._cache[account] = self.state.balance(account)
        return self._cache[account]

    def snapshot(self) -> None:
        events = self.store.all()
        self.snapshots.take(self.state, events[-1].seq if events else 0)

    def rebuild(self) -> Balances:
        """The balances rebuilt from the newest snapshot plus the events after it."""
        upto, balances = self.snapshots.latest()
        state = Balances(dict(balances))
        for event in self.store.events_after(upto):
            state.apply(event)
        return state
''',
    "tests/__init__.py": "",
    "tests/test_ledger.py": '''import unittest

from ledger.service import LedgerService


def busy_ledger():
    service = LedgerService()
    service.record("deposit", "alice", 10_000)
    service.record("deposit", "bob", 5_000)
    service.record("transfer", "alice", 2_500, to="bob")
    return service


class LedgerTests(unittest.TestCase):
    def test_deposit_and_withdraw(self):
        service = LedgerService()
        service.record("deposit", "alice", 1_000)
        service.record("withdraw", "alice", 400)
        self.assertEqual(service.state.balance("alice"), 600)

    def test_rejected_event_is_not_kept(self):
        service = busy_ledger()
        with self.assertRaises(ValueError):
            service.record("withdraw", "bob", 1_000_000)
        self.assertEqual(len(service.store.all()), 3)

    def test_balance_reflects_new_events(self):
        service = busy_ledger()
        self.assertEqual(service.balance("bob"), 7_500)
        service.record("deposit", "bob", 100)
        self.assertEqual(service.balance("bob"), 7_600)

    def test_snapshot_is_a_point_in_time_copy(self):
        service = busy_ledger()
        service.snapshot()
        service.record("deposit", "alice", 1)
        upto, balances = service.snapshots.latest()
        self.assertEqual((upto, balances["alice"]), (3, 7_500))

    def test_rebuild_matches_live_state(self):
        service = busy_ledger()
        service.snapshot()
        service.record("withdraw", "bob", 500)
        service.record("transfer", "bob", 1_000, to="carol")
        self.assertEqual(service.rebuild().balances, service.state.balances)

    def test_rebuild_without_snapshot(self):
        service = busy_ledger()
        self.assertEqual(service.rebuild().balances, {"alice": 7_500, "bob": 7_500})
''',
}
LEDGER_TURNS = [
    "Several tests in this project fail (run `python3 -m unittest discover -s tests -t .`). Find the root causes and fix them properly in "
    "the ledger package without changing the tests. Then explain each root cause in one or two sentences.",
]
