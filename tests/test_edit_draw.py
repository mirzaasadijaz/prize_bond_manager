"""Editing a recorded draw: its date, price, name and location (database layer).

Before this existed a mistyped draw date or price could only be fixed by deleting the draw and
typing every winning number again.
"""
import itertools

import pytest

from app.db import Database, DrawError
from app.processing.agent import WinAgent

from .conftest import numbers
from .test_agent import add_draw, win

OLD = "2025-01-01"


def bond_id(db, number):
    return next(b["id"] for b in db.list_bonds() if b["number"] == number)


def pending_numbers(db):
    return sorted(p["bond_number"] for p in db.list_pending())


@pytest.fixture
def stock(db):
    db.add_copy("A", numbers("100001-100010"), 750, OLD)
    db.add_copy("B", numbers("200001-200005"), 1500, OLD)
    return db


# ------------------------------------------------------------------ plain corrections
def test_name_and_location_can_be_corrected(stock):
    draw_id = add_draw(stock, [win("100002")], label="Draw 98", location="Lahore")
    result = stock.update_draw(draw_id, label="  Draw #98 ", location="Karachi")
    assert result == {"changed": ["label", "location"], "pending_removed": 0, "wins_updated": 0}
    draw = stock.get_draw(draw_id)
    assert (draw["label"], draw["location"], draw["draw_date"], draw["denomination"]) == (
        "Draw #98", "Karachi", "2026-10-01", 750)
    assert any(r["action"] == "Draw edited" and "Karachi" in r["details"]
               for r in stock.list_activity())


def test_name_and_location_can_be_cleared(stock):
    draw_id = add_draw(stock, [win("100002")], label="Draw 98", location="Lahore")
    stock.update_draw(draw_id, label="", location="   ")
    draw = stock.get_draw(draw_id)
    assert draw["label"] is None and draw["location"] is None


def test_the_numbers_of_the_draw_are_not_touched(stock):
    draw_id = add_draw(stock, [win("100002"), win("100003", "2nd Prize", 5000)])
    stock.update_draw(draw_id, draw_date="2026-10-15", denomination=None, label="x")
    assert sorted((n["number"], n["prize_label"], n["prize_amount"])
                  for n in stock.draw_numbers(draw_id)) == [
        ("100002", "1st Prize", None), ("100003", "2nd Prize", 5000)]
    (row,) = [d for d in stock.list_draws() if d["id"] == draw_id]
    assert (row["numbers"], row["draw_date"], row["denomination"]) == (2, "2026-10-15", None)


def test_nothing_to_change_writes_nothing(stock):
    draw_id = add_draw(stock, [win("100002")], label="Draw 98", location="Lahore")
    before = len(stock.list_activity())
    nothing = {"changed": [], "pending_removed": 0, "wins_updated": 0}
    assert stock.update_draw(draw_id) == nothing
    assert stock.update_draw(draw_id, draw_date="2026-10-01", denomination=750,
                             label="Draw 98", location=" Lahore ") == nothing
    assert len(stock.list_activity()) == before


# ------------------------------------------------------------------ what is refused
@pytest.mark.parametrize("bad", ["", "not-a-date", "2026-13-45", "01/10/2026", None])
def test_a_bad_date_is_refused(stock, bad):
    draw_id = add_draw(stock, [win("100002")])
    with pytest.raises(DrawError, match="2026-10-14"):
        stock.update_draw(draw_id, draw_date=bad)
    assert stock.get_draw(draw_id)["draw_date"] == "2026-10-01"


@pytest.mark.parametrize("bad", [0, -750, True, 7.5, "750"])
def test_a_bad_price_is_refused(stock, bad):
    draw_id = add_draw(stock, [win("100002")])
    with pytest.raises(DrawError, match="price"):
        stock.update_draw(draw_id, denomination=bad)
    assert stock.get_draw(draw_id)["denomination"] == 750


def test_a_draw_that_no_longer_exists_is_refused(stock):
    with pytest.raises(DrawError, match="no longer exists"):
        stock.update_draw(999, label="x")


def test_two_draws_cannot_share_a_date_and_a_price(stock):
    add_draw(stock, [win("100002")], date="2026-10-01", denomination=750)
    second = add_draw(stock, [win("100003")], date="2026-10-15", denomination=750)
    with pytest.raises(DrawError, match="already a draw on 2026-10-01 for Rs 750"):
        stock.update_draw(second, draw_date="2026-10-01")
    assert stock.get_draw(second)["draw_date"] == "2026-10-15"          # nothing was written
    # the price is part of a draw's identity: Rs 1500 on the same day is a different draw ...
    third = add_draw(stock, [win("200002")], date="2026-10-15", denomination=1500)
    assert stock.update_draw(third, draw_date="2026-10-01")["changed"] == ["draw_date"]
    # ... and so is 'any price'
    with pytest.raises(DrawError, match="already a draw on 2026-10-01 for Rs 750"):
        stock.update_draw(third, denomination=750)
    assert stock.update_draw(third, denomination=None)["changed"] == ["denomination"]
    with pytest.raises(DrawError, match="for any price"):
        stock.update_draw(add_draw(stock, [win("100004")], date="2026-11-01", denomination=750),
                          draw_date="2026-10-01", denomination=None)


# ------------------------------------------------------------------ approved wins
def test_approved_wins_follow_a_corrected_date_and_name(stock, agent):
    draw_id = add_draw(stock, [win("100002", amount=500)], date="2026-10-01",
                       label="Draw 98", location="Lahore")
    agent.scan()
    agent.approve_all()
    (w,) = stock.list_wins()
    assert (w["draw_date"], w["draw_label"]) == ("2026-10-01", "Draw 98")
    assert stock.update_draw(draw_id, draw_date="2026-10-15", label="Draw #98")[
        "wins_updated"] == 1
    (w,) = stock.list_wins()
    assert (w["draw_date"], w["draw_label"], w["prize_amount"], w["claim_status"]) == (
        "2026-10-15", "Draw #98", 500, "Not claimed yet")


def test_a_win_location_follows_unless_you_edited_it(stock, agent):
    draw_id = add_draw(stock, [win("100002"), win("100003")], location="Lahore")
    agent.scan()
    agent.approve_all()
    wins = {w["bond_number"]: w for w in stock.list_wins()}
    assert {w["location"] for w in wins.values()} == {"Lahore"}
    stock.update_win_details([wins["100003"]["id"]], location="Bank branch 7")   # edited by hand
    assert stock.update_draw(draw_id, location="Karachi")["wins_updated"] == 1
    after = {w["bond_number"]: w for w in stock.list_wins()}
    assert (after["100002"]["location"], after["100003"]["location"]) == (
        "Karachi", "Bank branch 7")


def test_wins_without_a_location_get_the_draws_new_one(stock, agent):
    draw_id = add_draw(stock, [win("100002")], location="")
    agent.scan()
    agent.approve_all()
    assert not stock.list_wins()[0]["location"]
    stock.update_draw(draw_id, location="Lahore")
    assert stock.list_wins()[0]["location"] == "Lahore"


def test_other_draws_wins_are_left_alone(stock, agent):
    first = add_draw(stock, [win("100002")], date="2026-10-01", location="Lahore")
    add_draw(stock, [win("100003")], date="2026-10-15", location="Lahore")
    agent.scan()
    agent.approve_all()
    stock.update_draw(first, draw_date="2026-09-01", location="Karachi")
    by_number = {w["bond_number"]: w for w in stock.list_wins()}
    assert (by_number["100002"]["draw_date"], by_number["100002"]["location"]) == (
        "2026-09-01", "Karachi")
    assert (by_number["100003"]["draw_date"], by_number["100003"]["location"]) == (
        "2026-10-15", "Lahore")


def test_the_price_cannot_change_under_approved_wins_of_another_price(stock, agent):
    draw_id = add_draw(stock, [win("100002")], denomination=750)       # a Rs 750 bond won
    agent.scan()
    agent.approve_all()
    with pytest.raises(DrawError, match="1 approved win"):
        stock.update_draw(draw_id, denomination=1500)
    assert stock.get_draw(draw_id)["denomination"] == 750
    assert stock.update_draw(draw_id, denomination=None)["changed"] == ["denomination"]
    stock.revert_wins([stock.list_wins()[0]["id"]])                     # undo the approval ...
    assert stock.update_draw(draw_id, denomination=1500)["changed"] == ["denomination"]


# ------------------------------------------------------------------ waiting matches
@pytest.fixture
def dated(stock):
    """Four bonds that all match a draw on 2026-10-06, each with a different reason to stop."""
    stock.bulk_update_bonds([bond_id(stock, "100003")], purchase_date="2026-10-05")
    stock.record_sale([bond_id(stock, "100004")], "2026-10-10", "Zed")
    stock.bulk_update_bonds([bond_id(stock, "100005")], last_prize_date="2026-10-03")
    draw_id = add_draw(stock, [win("100002"), win("100003"), win("100004"), win("100005")],
                       date="2026-10-06")
    WinAgent(stock).scan()
    assert pending_numbers(stock) == ["100002", "100003", "100004", "100005"]
    return stock, draw_id


@pytest.mark.parametrize("new_date, dropped", [
    ("2026-10-04", {"100003"}),                     # 100003 was bought on the 5th
    ("2026-10-11", {"100004"}),                     # 100004 belonged to a buyer from the 10th
    ("2026-10-03", {"100003", "100005"}),           # bought later, and its last prize was that day
    ("2026-10-08", set()),                          # every reason still allows it
])
def test_waiting_matches_that_stop_applying_are_dropped(dated, new_date, dropped):
    db, draw_id = dated
    result = db.update_draw(draw_id, draw_date=new_date)
    assert result["pending_removed"] == len(dropped)
    assert set(pending_numbers(db)) == {"100002", "100003", "100004", "100005"} - dropped
    assert WinAgent(db).scan(draw_id).new_pending == 0                 # the agent agrees


def test_a_new_price_drops_matches_of_bonds_with_another_price(stock, agent):
    draw_id = add_draw(stock, [win("100002"), win("200002")], denomination=None)   # any price
    agent.scan()
    assert pending_numbers(stock) == ["100002", "200002"]
    result = stock.update_draw(draw_id, denomination=1500)
    assert result["pending_removed"] == 1 and pending_numbers(stock) == ["200002"]
    stock.update_draw(draw_id, denomination=None)                       # 'any price' drops nothing
    assert pending_numbers(stock) == ["200002"]
    assert agent.scan(draw_id).new_pending == 1                         # the Rs 750 bond is back


def test_decisions_you_made_are_never_touched(stock):
    for n in ("100002", "100003", "100004"):
        stock.bulk_update_bonds([bond_id(stock, n)], purchase_date="2026-10-05")
    draw_id = add_draw(stock, [win("100002"), win("100003"), win("100004")], date="2026-10-06")
    WinAgent(stock).scan()
    waiting = {p["bond_number"]: p["pending_id"] for p in stock.list_pending()}
    stock.reject_pending([waiting["100003"]])
    stock.approve_pending([waiting["100002"]], include_siblings=False)
    # on the 4th all three bonds were bought *after* the draw
    result = stock.update_draw(draw_id, draw_date="2026-10-04")
    assert result["pending_removed"] == 1                               # only the undecided one
    assert pending_numbers(stock) == []
    assert [p["bond_number"] for p in stock.list_pending("rejected")] == ["100003"]
    (w,) = stock.list_wins()
    assert (w["bond_number"], w["draw_date"]) == ("100002", "2026-10-04")


def test_a_new_date_can_make_new_matches_so_the_agent_must_look_again(stock, agent):
    stock.bulk_update_bonds([bond_id(stock, "100002")], purchase_date="2026-10-05")
    draw_id = add_draw(stock, [win("100002")], date="2026-10-01")
    assert agent.scan().new_pending == 0                                # bought after the draw
    stock.update_draw(draw_id, draw_date="2026-10-10")
    assert stock.pending_count() == 0                                   # nothing by itself ...
    assert agent.scan(draw_id).new_pending == 1                         # ... until the agent looks


# ------------------------------------------------------------------ same rules as the scan
def _world(date, price):
    """The same bonds and one draw; every bond is a winner, so only the rules decide."""
    db = Database(":memory:")
    db.add_copy("A", numbers("100001-100006"), 750, OLD)
    db.add_copy("B", numbers("200001-200003"), 1500, OLD)
    db.bulk_update_bonds([bond_id(db, "100002")], purchase_date="2026-10-05")
    db.bulk_update_bonds([bond_id(db, "100003")], last_prize_date="2026-10-05")
    db.record_sale([bond_id(db, "100004")], "2026-10-07", "Zed")
    db.bulk_update_bonds([bond_id(db, "200002")], purchase_date="2026-10-09")
    draw_id = add_draw(db, [win(n) for n in ("100001", "100002", "100003", "100004", "100005",
                                             "200001", "200002", "200003")],
                       date=date, denomination=price)
    return db, draw_id


@pytest.mark.parametrize("date, price", list(itertools.product(
    ["2026-10-01", "2026-10-05", "2026-10-06", "2026-10-07", "2026-10-09", "2026-10-20"],
    [750, 1500, None])))
def test_an_edited_draw_ends_up_exactly_where_a_draw_entered_that_way_would(date, price):
    reference, ref_id = _world(date, price)
    WinAgent(reference).scan()
    edited, draw_id = _world("2026-10-06", 750)
    WinAgent(edited).scan()
    edited.update_draw(draw_id, draw_date=date, denomination=price)
    assert set(pending_numbers(edited)) <= set(pending_numbers(reference))     # nothing stale left
    WinAgent(edited).scan(draw_id)
    assert pending_numbers(edited) == pending_numbers(reference)               # and nothing missing
    reference.close()
    edited.close()
