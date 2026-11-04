"""Bulk edit of bonds and of copy prices (database layer).

``bulk_update_bonds`` moves several bonds into a copy (or out to loose storage) and sets their
location / purchase date / last-prize date in one atomic step; ``bulk_update_copy_price`` re-prices
whole copies.  Both used to have no tests at all.
"""
import pytest

from app.db import DuplicateBondError

from .conftest import numbers
from .test_agent import add_draw, win

OLD = "2025-01-01"


def by_number(db, number, copy_name="any"):
    rows = [b for b in db.list_bonds() if b["number"] == number
            and (copy_name == "any" or b["copy_name"] == copy_name)]
    assert len(rows) == 1, rows
    return rows[0]


def copy_id(db, name):
    return next(c["id"] for c in db.list_copies() if c["name"] == name)


def positions(db, copy_name):
    return sorted((b["position"], b["number"]) for b in db.list_bonds()
                  if b["copy_name"] == copy_name)


@pytest.fixture
def stock(db):
    """Copy A (5 bonds), copy B (3 bonds) and 3 loose bonds, all Rs 750."""
    db.add_copy("A", numbers("100001-100005"), 750, OLD)
    db.add_copy("B", numbers("200001-200003"), 750, OLD)
    db.add_loose_bonds(numbers("300001-300003"), 750, OLD)
    return db


# ------------------------------------------------------------------ moving bonds
def test_moving_bonds_into_a_copy_appends_them_in_selection_order(stock):
    ids = [by_number(stock, "300002")["id"], by_number(stock, "300001")["id"]]
    assert stock.bulk_update_bonds(ids, copy_id=copy_id(stock, "B")) == 2
    assert positions(stock, "B") == [(1, "200001"), (2, "200002"), (3, "200003"),
                                     (4, "300002"), (5, "300001")]
    assert stock.get_copy(copy_id(stock, "B"))["size"] == 5


def test_bonds_already_in_the_destination_keep_their_position(stock):
    ids = [by_number(stock, "200002")["id"], by_number(stock, "300001")["id"]]
    assert stock.bulk_update_bonds(ids, copy_id=copy_id(stock, "B")) == 2
    assert positions(stock, "B") == [(1, "200001"), (2, "200002"), (3, "200003"), (4, "300001")]


def test_moving_a_bond_out_of_a_copy_leaves_that_copys_size_alone(stock):
    stock.bulk_update_bonds([by_number(stock, "100005")["id"]], copy_id=copy_id(stock, "B"))
    assert stock.get_copy(copy_id(stock, "A"))["size"] == 5        # the copy keeps its size
    assert [p for p, _ in positions(stock, "A")] == [1, 2, 3, 4]


def test_moving_to_loose_storage_clears_copy_and_position(stock):
    stock.bulk_update_bonds([by_number(stock, "100003")["id"]], copy_id=None)
    row = by_number(stock, "100003")
    assert row["copy_id"] is None and row["position"] is None


def test_moving_into_a_copy_whose_bonds_were_removed_uses_the_next_free_slot(stock):
    b = copy_id(stock, "B")
    stock.delete_bonds([x["id"] for x in stock.list_bonds() if x["copy_name"] == "B"])
    stock.bulk_update_bonds([by_number(stock, "300001")["id"]], copy_id=b)
    assert positions(stock, "B") == [(4, "300001")]                 # B kept its size of 3
    assert stock.get_copy(b)["first_number"] == "200001"            # and its remembered first bond


def test_a_number_the_destination_already_holds_is_refused_and_nothing_moves(stock):
    stock.add_loose_bonds(numbers("100001"), 750, OLD)              # twin of A's first bond
    twin = next(b for b in stock.list_bonds() if b["number"] == "100001" and b["copy_id"] is None)
    fine = by_number(stock, "300001")
    with pytest.raises(DuplicateBondError, match="already holds"):
        stock.bulk_update_bonds([fine["id"], twin["id"]], copy_id=copy_id(stock, "A"))
    assert by_number(stock, "300001")["copy_id"] is None            # all or nothing


def test_the_same_number_twice_in_the_selection_is_refused(stock):
    stock.add_copy("T1", numbers("500001"), 750, OLD)
    stock.add_copy("T2", numbers("500001"), 750, OLD)               # same number in two copies is fine
    twins = [b["id"] for b in stock.list_bonds() if b["number"] == "500001"]
    assert len(twins) == 2
    with pytest.raises(DuplicateBondError, match="selected bonds"):
        stock.bulk_update_bonds(twins, copy_id=copy_id(stock, "A"))
    assert stock.bulk_update_bonds(twins, copy_id=None) == 2        # loose storage may hold twins


def test_the_same_number_at_another_price_is_not_a_duplicate(stock):
    stock.add_loose_bonds(numbers("100001"), 1500, OLD)
    other = next(b for b in stock.list_bonds()
                 if b["number"] == "100001" and b["denomination"] == 1500)
    assert stock.bulk_update_bonds([other["id"]], copy_id=copy_id(stock, "A")) == 1
    assert sorted(b["denomination"] for b in stock.list_bonds()
                  if b["number"] == "100001" and b["copy_name"] == "A") == [750, 1500]


# ------------------------------------------------------------------ what is refused
def test_sold_bonds_cannot_be_bulk_edited_and_nothing_changes(stock):
    ids = [by_number(stock, "100001")["id"], by_number(stock, "100002")["id"]]
    stock.record_sale([ids[1]], "2026-02-01", "Zed")
    with pytest.raises(ValueError, match="was sold"):
        stock.bulk_update_bonds(ids, location="Safe")
    assert by_number(stock, "100001")["location"] is None


def test_a_bulk_edit_needs_bonds_and_a_field_to_change(stock):
    bid = by_number(stock, "100001")["id"]
    with pytest.raises(ValueError, match="at least one field"):
        stock.bulk_update_bonds([bid])
    with pytest.raises(ValueError, match="at least one bond"):
        stock.bulk_update_bonds([], location="x")
    with pytest.raises(ValueError, match="no longer exist"):
        stock.bulk_update_bonds([99999], location="x")
    with pytest.raises(ValueError, match="no longer exist"):
        stock.bulk_update_bonds([bid], copy_id=99999)               # destination was deleted


# ------------------------------------------------------------------ location and dates
def test_location_and_dates_can_be_set_and_cleared_in_bulk(stock):
    names = ("100001", "100002")
    ids = [by_number(stock, n)["id"] for n in names]
    stock.bulk_update_bonds(ids, location="  Bank locker ", purchase_date="2025-06-01",
                            last_prize_date="2026-01-01")
    for n in names:
        row = by_number(stock, n)
        assert (row["location"], row["purchase_date"], row["last_prize_date"]) == (
            "Bank locker", "2025-06-01", "2026-01-01")
    assert by_number(stock, "100003")["location"] is None           # the others are untouched
    stock.bulk_update_bonds(ids, location="", purchase_date="", last_prize_date="")
    for n in names:
        row = by_number(stock, n)
        assert (row["location"], row["purchase_date"], row["last_prize_date"]) == (None, None, None)


def test_only_the_fields_you_choose_are_changed(stock):
    bid = by_number(stock, "100001")["id"]
    stock.bulk_update_bonds([bid], location="Safe")
    row = by_number(stock, "100001")
    assert (row["location"], row["purchase_date"], row["copy_name"], row["position"]) == (
        "Safe", OLD, "A", 1)


@pytest.mark.parametrize("field", ["purchase_date", "last_prize_date"])
@pytest.mark.parametrize("bad", ["not-a-date", "2026-13-45", "14/10/2026"])
def test_a_date_that_is_not_a_date_is_refused(stock, field, bad):
    bid = by_number(stock, "100001")["id"]
    with pytest.raises(ValueError, match="2026-10-14"):
        stock.bulk_update_bonds([bid], **{field: bad})
    assert by_number(stock, "100001")[field] in (None, OLD)         # nothing was written


def test_changing_dates_removes_matches_that_no_longer_apply(stock, agent):
    add_draw(stock, [win("100002"), win("100004")], date="2026-10-01")
    assert agent.scan().new_pending == 2
    stock.bulk_update_bonds([by_number(stock, "100002")["id"]],
                            purchase_date="2026-11-01")             # bought after the draw
    stock.bulk_update_bonds([by_number(stock, "100004")["id"]],
                            last_prize_date="2026-10-01")           # took a prize that very day
    assert stock.pending_count() == 0
    assert agent.scan().new_pending == 0                            # and the agent agrees


def test_clearing_a_date_makes_a_match_possible_so_the_agent_must_run_again(stock, agent):
    add_draw(stock, [win("100002")], date="2026-10-01")
    bid = by_number(stock, "100002")["id"]
    stock.bulk_update_bonds([bid], purchase_date="2026-11-01")
    assert agent.scan().new_pending == 0
    stock.bulk_update_bonds([bid], purchase_date="")
    assert stock.pending_count() == 0                               # nothing happens by itself ...
    assert agent.scan().new_pending == 1                            # ... until the agent looks again


def test_a_bulk_edit_is_written_to_the_history(stock):
    stock.bulk_update_bonds([by_number(stock, "100001")["id"]], location="Safe")
    assert any(row["action"] == "Bonds bulk edited" for row in stock.list_activity())


# ------------------------------------------------------------------ it must scale
def test_a_large_bulk_move_does_one_update_per_bond_and_no_per_bond_lookups(db):
    n = 3000
    db.add_loose_bonds(numbers(f"1000000-{1000000 + n - 1}"), 100, OLD)
    db.add_copy("Big", numbers("9000000"), 100, OLD)
    ids = [b["id"] for b in db.list_bonds() if b["copy_id"] is None]
    statements: list[str] = []
    db.conn.set_trace_callback(statements.append)
    try:
        assert db.bulk_update_bonds(ids, copy_id=copy_id(db, "Big")) == n
    finally:
        db.conn.set_trace_callback(None)
    assert len(statements) < 1.5 * n, len(statements)               # was ~2n before
    assert positions(db, "Big")[-1] == (n + 1, f"{1000000 + n - 1}")


# ------------------------------------------------------------------ copy prices
def test_a_bulk_price_change_re_prices_held_bonds_and_skips_sold_ones(stock):
    stock.record_sale([by_number(stock, "100001")["id"]], "2026-02-01", "Zed")
    result = stock.bulk_update_copy_price([copy_id(stock, "A")], 1500)
    assert result == {"copies": 1, "updated": 4, "sold_skipped": 1, "pending_removed": 0}
    held = [b for b in stock.list_bonds() if b["copy_name"] == "A" and not b["sale_id"]]
    assert {b["denomination"] for b in held} == {1500}
    assert by_number(stock, "100001")["denomination"] == 750        # sold at the old price
    assert {b["denomination"] for b in stock.list_bonds() if b["copy_name"] == "B"} == {750}


def test_a_price_change_drops_matches_for_draws_of_another_price(stock, agent):
    add_draw(stock, [win("100002")], denomination=750)
    assert agent.scan().new_pending == 1
    result = stock.bulk_update_copy_price([copy_id(stock, "A")], 1500)
    assert result["pending_removed"] == 1 and stock.pending_count() == 0


def test_a_price_change_can_create_matches_so_the_agent_must_run_again(stock, agent):
    add_draw(stock, [win("100002")], denomination=1500)
    assert agent.scan().new_pending == 0                           # the copy is Rs 750: no match
    stock.bulk_update_copy_price([copy_id(stock, "A")], 1500)
    assert stock.pending_count() == 0                               # nothing happens by itself ...
    assert agent.scan().new_pending == 1                            # ... until the agent looks again


def test_a_price_change_is_refused_when_a_copy_would_hold_one_number_twice(stock):
    d = copy_id(stock, "A")
    stock.append_to_copy(d, numbers("100001"), 1500, OLD)           # 100001 at Rs 750 and Rs 1500
    with pytest.raises(DuplicateBondError, match="more than once"):
        stock.bulk_update_copy_price([d], 750)
    assert {b["denomination"] for b in stock.list_bonds() if b["copy_name"] == "A"} == {750, 1500}


def test_a_price_change_is_refused_when_it_clashes_with_a_sold_bond(stock):
    a = copy_id(stock, "A")
    stock.append_to_copy(a, numbers("100001"), 1500, OLD)
    sold = next(b for b in stock.list_bonds()
                if b["number"] == "100001" and b["denomination"] == 1500)
    stock.record_sale([sold["id"]], "2026-02-01", "Zed")           # a sold Rs 1500 bond 100001
    stock.delete_bonds([next(b["id"] for b in stock.list_bonds()
                             if b["number"] == "100001" and b["denomination"] == 750)])
    stock.append_to_copy(a, numbers("100001"), 750, OLD)            # a held Rs 750 twin appears
    with pytest.raises(DuplicateBondError, match="sold bond"):
        stock.bulk_update_copy_price([a], 1500)


def test_a_price_change_validates_its_input(stock):
    a = copy_id(stock, "A")
    with pytest.raises(ValueError, match="at least one copy"):
        stock.bulk_update_copy_price([], 750)
    with pytest.raises(ValueError, match="price"):
        stock.bulk_update_copy_price([a], 0)
    with pytest.raises(ValueError, match="price"):
        stock.bulk_update_copy_price([a], True)
    with pytest.raises(ValueError, match="no longer exist"):
        stock.bulk_update_copy_price([9999], 750)
