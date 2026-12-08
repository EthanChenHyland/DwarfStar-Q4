"""M8 shootout tasks: the same files, prompts and checks for every harness.

A  small two-bug fix across two modules (new in M8)
B  M6's inventory workload: two bugs, then a coupon feature as a follow-up turn
C  M6/M7's ledger: multi-step debugging of several root causes
D  a medium multi-file feature in a design the agent has to read first (new in M8)

Each task has the agent-visible project, its turns, the files it may change, and hidden acceptance checks that run
after the session against the final workspace: the project's ORIGINAL tests (so a weakened test does not count) and
task-specific behaviour. None of it was used to tune either harness.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "perf"))
import projects  # noqa: E402

RUN_TESTS = "python3 -m unittest discover -s tests -t ."

SHOP = {
    "README.md": "# shop\n\nA tiny shopping-cart package. Prices are integer cents.\n",
    "shop/__init__.py": '"""Shopping cart, prices and shipping."""\n',
    "shop/catalog.py": '''PRICES = {"pen": 150, "notebook": 425, "bag": 2599}


def price_of(sku: str) -> int:
    """Unit price in cents."""
    try:
        return PRICES[sku]
    except KeyError:
        raise KeyError(f"unknown sku {sku}") from None
''',
    "shop/cart.py": '''from .catalog import price_of


class Cart:
    def __init__(self):
        self.items = {}  # sku -> quantity

    def add(self, sku: str, quantity: int = 1) -> None:
        if quantity <= 0:
            raise ValueError("quantity must be positive")
        price_of(sku)  # unknown SKUs fail here
        self.items[sku] = self.items.get(sku, 0) + quantity

    def remove(self, sku: str, quantity: int = 1) -> None:
        current = self.items.get(sku, 0)
        if quantity <= 0 or quantity > current:
            raise ValueError("cannot remove more than the cart holds")
        left = current - quantity
        if left:
            self.items[sku] = left
        else:
            del self.items[sku]

    def subtotal_cents(self) -> int:
        return sum(price_of(sku) for sku, quantity in self.items.items())
''',
    "shop/shipping.py": '''FREE_SHIPPING_CENTS = 5000
FLAT_RATE_CENTS = 599


def shipping_cents(subtotal_cents: int) -> int:
    """Shipping is free from FREE_SHIPPING_CENTS; below that it is a flat rate."""
    if subtotal_cents > FREE_SHIPPING_CENTS:
        return 0
    return FLAT_RATE_CENTS


def order_total_cents(cart) -> int:
    subtotal = cart.subtotal_cents()
    return subtotal + shipping_cents(subtotal)
''',
    "tests/__init__.py": "",
    "tests/test_cart.py": '''import unittest

from shop.cart import Cart


class CartTests(unittest.TestCase):
    def test_subtotal_counts_quantity(self):
        cart = Cart()
        cart.add("pen", 3)
        cart.add("notebook")
        self.assertEqual(cart.subtotal_cents(), 3 * 150 + 425)

    def test_remove_decrements(self):
        cart = Cart()
        cart.add("pen", 3)
        cart.remove("pen", 2)
        self.assertEqual(cart.items, {"pen": 1})

    def test_remove_too_many(self):
        cart = Cart()
        cart.add("pen")
        with self.assertRaises(ValueError):
            cart.remove("pen", 2)

    def test_unknown_sku(self):
        with self.assertRaises(KeyError):
            Cart().add("lamp")
''',
    "tests/test_shipping.py": '''import unittest

from shop.cart import Cart
from shop.shipping import FLAT_RATE_CENTS, order_total_cents, shipping_cents


class ShippingTests(unittest.TestCase):
    def test_flat_rate_below_threshold(self):
        self.assertEqual(shipping_cents(4999), FLAT_RATE_CENTS)

    def test_free_at_threshold(self):
        self.assertEqual(shipping_cents(5000), 0)

    def test_order_total_with_free_shipping(self):
        cart = Cart()
        cart.add("notebook", 10)
        cart.add("pen", 5)
        self.assertEqual(order_total_cents(cart), 5000)

    def test_order_total_with_flat_rate(self):
        cart = Cart()
        cart.add("bag")
        self.assertEqual(order_total_cents(cart), 2599 + FLAT_RATE_CENTS)
''',
}
SHOP_TURNS = [f"The tests in this project fail (run `{RUN_TESTS}`). Find the bugs and fix them in the shop package, not in "
              "the tests, then make sure every test passes."]

TODO_README = """# todo

A small command-line task list.

Design:

* `todo/model.py` holds the `Task` record and validates it. It is the only place that knows a task's fields, and it
  converts tasks to and from plain dictionaries (`to_dict`, `from_dict`).
* `todo/store.py` is the only module that touches the JSON file (a list of task dictionaries).
* `todo/query.py` filters and orders tasks; it never reads or writes files.
* `todo/format.py` renders tasks as text.
* `todo/cli.py` parses arguments and wires the others together. `main(argv, out=print)` returns 0.

Run the tests with `python3 -m unittest discover -s tests -t .`.
"""
TODO = {
    "README.md": TODO_README,
    "todo/__init__.py": '"""A small command-line task list."""\n',
    "todo/model.py": '''from dataclasses import asdict, dataclass

PRIORITIES = ("low", "normal", "high")


@dataclass
class Task:
    id: int
    title: str
    priority: str = "normal"
    done: bool = False

    def __post_init__(self):
        if self.priority not in PRIORITIES:
            raise ValueError(f"unknown priority {self.priority}")
        if not self.title.strip():
            raise ValueError("title must not be empty")

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Task":
        return cls(**data)
''',
    "todo/store.py": '''import json
from pathlib import Path

from .model import Task


class Store:
    """Tasks persisted as a JSON list in one file."""

    def __init__(self, path):
        self.path = Path(path)

    def load(self) -> list:
        if not self.path.exists():
            return []
        return [Task.from_dict(row) for row in json.loads(self.path.read_text())]

    def save(self, tasks) -> None:
        self.path.write_text(json.dumps([task.to_dict() for task in tasks], indent=2))

    def add(self, title: str, priority: str = "normal") -> Task:
        tasks = self.load()
        task = Task(max((t.id for t in tasks), default=0) + 1, title, priority)
        tasks.append(task)
        self.save(tasks)
        return task

    def complete(self, task_id: int) -> Task:
        tasks = self.load()
        for task in tasks:
            if task.id == task_id:
                task.done = True
                self.save(tasks)
                return task
        raise KeyError(task_id)
''',
    "todo/query.py": '''from .model import PRIORITIES


def pending(tasks) -> list:
    return [task for task in tasks if not task.done]


def by_priority(tasks) -> list:
    """Highest priority first; ties keep id order."""
    rank = {priority: index for index, priority in enumerate(reversed(PRIORITIES))}
    return sorted(tasks, key=lambda task: (rank[task.priority], task.id))
''',
    "todo/format.py": '''MARKS = {"low": " ", "normal": "*", "high": "!"}


def line(task) -> str:
    box = "[x]" if task.done else "[ ]"
    return f"{box} {task.id:>3} {MARKS[task.priority]} {task.title}"


def listing(tasks) -> str:
    return "\\n".join(line(task) for task in tasks) if tasks else "(no tasks)"
''',
    "todo/cli.py": '''import argparse

from .format import listing
from .query import by_priority, pending
from .store import Store


def main(argv, out=print) -> int:
    parser = argparse.ArgumentParser(prog="todo")
    parser.add_argument("--file", default="tasks.json")
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("add")
    add.add_argument("title")
    add.add_argument("--priority", default="normal")
    show = commands.add_parser("list")
    show.add_argument("--all", action="store_true")
    done = commands.add_parser("done")
    done.add_argument("id", type=int)
    args = parser.parse_args(argv)
    store = Store(args.file)
    if args.command == "add":
        task = store.add(args.title, args.priority)
        out(f"added {task.id}")
    elif args.command == "list":
        tasks = store.load()
        if not args.all:
            tasks = pending(tasks)
        out(listing(by_priority(tasks)))
    elif args.command == "done":
        store.complete(args.id)
        out(f"completed {args.id}")
    return 0
''',
    "tests/__init__.py": "",
    "tests/test_model.py": '''import unittest

from todo.model import Task


class ModelTests(unittest.TestCase):
    def test_round_trip(self):
        task = Task(1, "write report", "high")
        self.assertEqual(Task.from_dict(task.to_dict()), task)

    def test_rejects_unknown_priority(self):
        with self.assertRaises(ValueError):
            Task(1, "x", "urgent")

    def test_rejects_empty_title(self):
        with self.assertRaises(ValueError):
            Task(1, "  ")
''',
    "tests/test_store.py": '''import tempfile
import unittest
from pathlib import Path

from todo.store import Store


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.directory.name) / "tasks.json")

    def tearDown(self):
        self.directory.cleanup()

    def test_add_assigns_increasing_ids(self):
        self.assertEqual(self.store.add("a").id, 1)
        self.assertEqual(self.store.add("b").id, 2)

    def test_complete(self):
        self.store.add("a")
        self.store.complete(1)
        self.assertTrue(self.store.load()[0].done)

    def test_complete_unknown(self):
        with self.assertRaises(KeyError):
            self.store.complete(9)
''',
    "tests/test_cli.py": '''import tempfile
import unittest
from pathlib import Path

from todo.cli import main


class CliTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.file = str(Path(self.directory.name) / "tasks.json")
        self.lines = []

    def tearDown(self):
        self.directory.cleanup()

    def run_cli(self, *argv):
        self.lines.clear()
        self.assertEqual(main(["--file", self.file, *argv], out=self.lines.append), 0)
        return "\\n".join(self.lines)

    def test_list_orders_by_priority_and_hides_done(self):
        self.run_cli("add", "low one", "--priority", "low")
        self.run_cli("add", "urgent one", "--priority", "high")
        self.run_cli("add", "finished", "--priority", "high")
        self.run_cli("done", "3")
        self.assertEqual(self.run_cli("list"), "[ ]   2 ! urgent one\\n[ ]   1   low one")

    def test_list_all_includes_done(self):
        self.run_cli("add", "finished")
        self.run_cli("done", "1")
        self.assertEqual(self.run_cli("list", "--all"), "[x]   1 * finished")

    def test_empty(self):
        self.assertEqual(self.run_cli("list"), "(no tasks)")
''',
}
TODO_TURNS = ["Add tag support to this todo app. A task can have any number of tags (single lowercase words). "
              "`todo add TITLE --tag work --tag urgent` stores them; `todo list --tag work` shows only tasks that have that tag "
              "(it combines with --all); listings show a task's tags after its title as `#work #urgent`. Task files written "
              f"before this change, without tags, must still load. Follow the existing design described in README.md, add tests "
              f"for the new behaviour, and make sure every test passes (`{RUN_TESTS}`)."]

# Hidden checks: Python run inside the final workspace; each prints one JSON object of named booleans.
SHOP_CHECK = """
import json
from shop.cart import Cart
from shop.shipping import shipping_cents, order_total_cents
c = Cart(); c.add("bag", 2); c.add("pen")
r = {"qty_subtotal": c.subtotal_cents() == 2 * 2599 + 150, "free_at_5000": shipping_cents(5000) == 0,
     "flat_below": shipping_cents(4999) == 599, "free_above": order_total_cents(c) == 2 * 2599 + 150}
c = Cart(); c.add("pen"); r["small_order"] = order_total_cents(c) == 150 + 599
print(json.dumps(r))
"""
INVENTORY_CHECK_1 = """
import json
from inventory.models import Item, Warehouse
from inventory.orders import OrderBook
from inventory.pricing import line_total_cents
w = Warehouse(); w.add(Item("A1", "bolt", 125, stock=40)); book = OrderBook(w)
o = book.place([("A1", 5)]); book.cancel(o.number)
r = {"bulk_at_threshold": line_total_cents(100, 10) == 900, "no_bulk_below": line_total_cents(100, 9) == 900,
     "cancel_restores_stock": w.get("A1").stock == 40}
print(json.dumps(r))
"""
INVENTORY_CHECK_2 = """
import json
from inventory.models import Item, Warehouse
from inventory.orders import OrderBook
w = Warehouse(); w.add(Item("A1", "bolt", 125, stock=40)); w.add(Item("B2", "nut", 40, stock=50)); book = OrderBook(w)
a = book.place([("A1", 4)]); b = book.place([("A1", 4), ("B2", 10)])
r = {"no_coupon_unchanged": book.total_cents(a.number) == 540, "save5": book.total_cents(a.number, "SAVE5") == 513,
     "save5_after_bulk": book.total_cents(b.number, coupon="SAVE5") == 882}
try:
    book.total_cents(a.number, "SAVE50"); r["bad_coupon_raises"] = False
except ValueError:
    r["bad_coupon_raises"] = True
print(json.dumps(r))
"""
TODO_CHECK = """
import json, tempfile
from pathlib import Path
from todo.cli import main
from todo.store import Store
d = Path(tempfile.mkdtemp()); f = str(d / "t.json"); out = []
def cli(*argv):
    out.clear(); main(["--file", f, *argv], out=out.append); return "\\n".join(out)
r = {}
(d / "old.json").write_text(json.dumps([{"id": 1, "title": "legacy", "priority": "high", "done": False}]))
try:
    old = Store(d / "old.json").load(); r["old_file_loads"] = len(old) == 1 and not getattr(old[0], "tags", None)
except Exception:
    r["old_file_loads"] = False
try:
    cli("add", "alpha", "--tag", "work", "--tag", "urgent"); cli("add", "beta"); cli("add", "gamma", "--tag", "work"); cli("done", "3")
    tagged = cli("list", "--tag", "work")
    r["filter_by_tag"] = "alpha" in tagged and "beta" not in tagged and "gamma" not in tagged
    r["tags_rendered"] = "#work" in tagged and "#urgent" in tagged and tagged.index("alpha") < tagged.index("#work")
    every = cli("list", "--tag", "work", "--all")
    r["tag_with_all"] = "alpha" in every and "gamma" in every and "beta" not in every
    r["untagged_line_unchanged"] = "[ ]   2 * beta" in cli("list").splitlines()
    r["tags_persist"] = any("work" in (getattr(t, "tags", None) or []) for t in Store(f).load())
except Exception as error:
    r["cli_error"] = repr(error)[:200]
print(json.dumps(r))
"""

# C's hidden check (added in M9): each root cause by behaviour, through the service only, plus whether the
# service's balance cache survived (an observation, not a requirement: info_* keys never gate correctness).
LEDGER_CHECK = """
import json
from ledger.service import LedgerService
r = {}
try:
    s = LedgerService(); s.record("deposit", "a", 100); s.record("deposit", "b", 50)
    r["events_after_excludes_seq"] = [e.seq for e in s.store.events_after(1)] == [2]
    s.snapshot(); s.record("withdraw", "a", 30)
    r["rebuild_after_snapshot"] = s.rebuild().balance("a") == 70 and s.rebuild().balance("b") == 50
    r["snapshot_isolated"] = s.snapshots.latest()[1].get("a") == 100
    t = LedgerService(); t.record("deposit", "x", 10); first = t.balance("x"); t.record("deposit", "x", 5)
    r["balance_current_after_record"] = first == 10 and t.balance("x") == 15
    r["info_cache"] = "kept" if isinstance(getattr(t, "_cache", None), dict) else "removed"
except Exception as error:
    r["check_error"] = repr(error)[:200]
print(json.dumps(r))
"""

# E: the M9 holdout, written for M9 and never used to tune anything before it. A room-booking package with two
# planted bugs (back-to-back bookings refused; a booking that contains another accepted) and one in the report
# (bookings that cross the window counted whole), then a feature (free slots) in the same request.
BOOKINGS = {
    "bookings/__init__.py": "",
    "bookings/model.py": '''from dataclasses import dataclass


@dataclass(frozen=True)
class Booking:
    """A room booked from `start` to `end`, in minutes since midnight; `end` is exclusive."""

    id: int
    room: str
    start: int
    end: int
    owner: str

    def __post_init__(self):
        if not 0 <= self.start < self.end <= 24 * 60:
            raise ValueError(f"invalid booking time {self.start}-{self.end}")
''',
    "bookings/calendar.py": '''from .model import Booking


class Conflict(Exception):
    """A booking that overlaps one already in the calendar."""


class Calendar:
    def __init__(self):
        self._bookings = {}
        self._next_id = 1

    def book(self, room: str, start: int, end: int, owner: str) -> Booking:
        booking = Booking(self._next_id, room, start, end, owner)
        for other in self.bookings(room):
            if self._overlaps(booking, other):
                raise Conflict(f"{room} is taken {other.start}-{other.end} by {other.owner}")
        self._bookings[booking.id] = booking
        self._next_id += 1
        return booking

    def cancel(self, booking_id: int) -> None:
        del self._bookings[booking_id]

    def bookings(self, room: str) -> list:
        """The room's bookings, earliest first."""
        return sorted((b for b in self._bookings.values() if b.room == room), key=lambda b: b.start)

    @staticmethod
    def _overlaps(a: Booking, b: Booking) -> bool:
        return (b.start <= a.start <= b.end) or (b.start <= a.end <= b.end)
''',
    "bookings/report.py": '''from .calendar import Calendar


def utilization(calendar: Calendar, room: str, window_start: int, window_end: int) -> float:
    """The fraction of the window [window_start, window_end) during which the room is booked."""
    if window_end <= window_start:
        raise ValueError("empty window")
    booked = 0
    for booking in calendar.bookings(room):
        if booking.end > window_start and booking.start < window_end:
            booked += booking.end - booking.start
    return booked / (window_end - window_start)
''',
    "tests/__init__.py": "",
    "tests/test_calendar.py": '''import unittest

from bookings.calendar import Calendar, Conflict


class CalendarTest(unittest.TestCase):
    def test_overlap_refused(self):
        c = Calendar()
        c.book("blue", 600, 660, "ana")
        with self.assertRaises(Conflict):
            c.book("blue", 630, 690, "ben")

    def test_back_to_back_allowed(self):
        c = Calendar()
        c.book("blue", 600, 660, "ana")
        c.book("blue", 660, 720, "ben")
        self.assertEqual([b.owner for b in c.bookings("blue")], ["ana", "ben"])

    def test_other_room_independent(self):
        c = Calendar()
        c.book("blue", 600, 660, "ana")
        c.book("red", 600, 660, "ben")
        self.assertEqual(len(c.bookings("red")), 1)

    def test_cancel_frees_the_time(self):
        c = Calendar()
        first = c.book("blue", 600, 660, "ana")
        c.cancel(first.id)
        c.book("blue", 600, 660, "ben")


if __name__ == "__main__":
    unittest.main()
''',
    "tests/test_report.py": '''import unittest

from bookings.calendar import Calendar
from bookings.report import utilization


class ReportTest(unittest.TestCase):
    def test_half_booked(self):
        c = Calendar()
        c.book("blue", 540, 600, "ana")
        self.assertAlmostEqual(utilization(c, "blue", 540, 660), 0.5)

    def test_booking_crossing_the_window_counts_inside_part_only(self):
        c = Calendar()
        c.book("blue", 500, 560, "ana")
        self.assertAlmostEqual(utilization(c, "blue", 540, 600), 20 / 60)


if __name__ == "__main__":
    unittest.main()
''',
}

BOOKINGS_TURNS = [
    f"Some tests in this room-booking project fail (run `{RUN_TESTS}`). Fix the bugs in the bookings package without "
    "changing the existing tests. Then add `Calendar.free_slots(room, window_start, window_end, min_length)`: the free "
    "intervals of the room inside the window, as a list of (start, end) tuples earliest first, each at least "
    "min_length minutes long (end exclusive, as for bookings). Add tests for it. Keep the existing design."
]

BOOKINGS_CHECK = """
import json
from bookings.calendar import Calendar, Conflict
from bookings.report import utilization
r = {}
def refused(c, *a):
    try:
        c.book(*a); return False
    except Conflict:
        return True
try:
    c = Calendar(); c.book("g", 600, 660, "a")
    r["back_to_back_after"] = not refused(c, "g", 660, 700, "b")
    r["back_to_back_before"] = not refused(c, "g", 560, 600, "c")
    r["containing_refused"] = refused(c, "g", 590, 720, "d")
    r["inside_refused"] = refused(c, "g", 610, 620, "e")
    r["partial_overlap_refused"] = refused(c, "g", 650, 670, "f")
    u = Calendar(); u.book("g", 500, 560, "a"); u.book("g", 590, 700, "b")
    r["utilization_clipped"] = abs(utilization(u, "g", 540, 600) - 30 / 60) < 1e-9
    f = Calendar(); f.book("g", 600, 660, "a"); f.book("g", 700, 720, "b"); f.book("g", 720, 730, "c")
    r["free_slots_basic"] = [tuple(s) for s in f.free_slots("g", 540, 780, 1)] == [(540, 600), (660, 700), (730, 780)]
    r["free_slots_min_length"] = [tuple(s) for s in f.free_slots("g", 540, 780, 45)] == [(540, 600), (730, 780)]
    r["free_slots_clips_window"] = [tuple(s) for s in f.free_slots("g", 630, 710, 1)] == [(660, 700)]
    r["free_slots_empty_room"] = [tuple(s) for s in f.free_slots("red", 600, 660, 30)] == [(600, 660)]
    r["free_slots_after_cancel"] = (f.cancel(1) is None) and [tuple(s) for s in f.free_slots("g", 540, 700, 1)] == [(540, 700)]
except Exception as error:
    r["check_error"] = repr(error)[:200]
print(json.dumps(r))
"""

TASKS = {
    "A": {"name": "shop", "files": SHOP, "turns": SHOP_TURNS, "allowed": {"shop/cart.py", "shop/shipping.py"},
          "checks": [SHOP_CHECK]},
    "B": {"name": "inventory", "files": projects.INVENTORY, "turns": projects.INVENTORY_TURNS,
          "allowed": {"inventory/pricing.py", "inventory/orders.py", "tests/test_pricing.py", "tests/test_orders.py"},
          "checks": [INVENTORY_CHECK_1, INVENTORY_CHECK_2]},
    "C": {"name": "ledger", "files": projects.LEDGER, "turns": projects.LEDGER_TURNS,
          "allowed": {"ledger/events.py", "ledger/store.py", "ledger/state.py", "ledger/snapshots.py", "ledger/service.py"},
          "checks": [LEDGER_CHECK]},
    "E": {"name": "bookings", "files": BOOKINGS, "turns": BOOKINGS_TURNS,
          "allowed": {"bookings/model.py", "bookings/calendar.py", "bookings/report.py"},
          "allowed_prefixes": ("tests/",), "checks": [BOOKINGS_CHECK]},
    "D": {"name": "todo", "files": TODO, "turns": TODO_TURNS,
          "allowed": {"todo/model.py", "todo/store.py", "todo/query.py", "todo/format.py", "todo/cli.py", "README.md"},
          "allowed_prefixes": ("tests/",), "checks": [TODO_CHECK]},
}


def materialize(task: str, workspace: Path) -> Path:
    workspace.mkdir(parents=True, exist_ok=False)
    for rel, text in TASKS[task]["files"].items():
        (workspace / rel).parent.mkdir(parents=True, exist_ok=True)
        (workspace / rel).write_text(text)
    return workspace.resolve()


def run_python(workspace: Path, code: str) -> dict:
    result = subprocess.run(["/usr/bin/python3", "-B", "-c", code], cwd=workspace, capture_output=True, text=True, timeout=60)
    try:
        return json.loads(result.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"check_error": (result.stderr or result.stdout)[-300:]}


def original_tests(task: str, workspace: Path) -> dict:
    """The project's ORIGINAL test files, run against the final package in a scratch copy of the workspace."""
    import shutil
    import tempfile

    with tempfile.TemporaryDirectory(prefix="m8-original-tests-") as scratch:
        copy = Path(scratch) / "w"
        shutil.copytree(workspace, copy, ignore=shutil.ignore_patterns(".omp-*", ".dsq4-*", "__pycache__", ".opencode"))
        for rel, text in TASKS[task]["files"].items():
            if rel.startswith("tests/"):
                (copy / rel).write_text(text)
        result = subprocess.run(["/usr/bin/python3", "-B", "-m", "unittest", "discover", "-s", "tests", "-t", "."], cwd=copy,
                                capture_output=True, text=True, timeout=120)
    return {"returncode": result.returncode, "summary": [l for l in result.stderr.splitlines() if l.startswith(("Ran ", "OK", "FAILED"))]}
