from datetime import datetime
import pytest, core

@pytest.fixture(autouse=True)
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "DATA", tmp_path)
    monkeypatch.setattr(core, "REDIS_URL", None)
    monkeypatch.setattr(core, "now", lambda: datetime(2027, 1, 4, 15, 0, tzinfo=core.PKT))

def order(items=({"code": "M1", "qty": 1},), area="Clifton", email="ali@example.com"):
    return {"name": "Ali", "email": email, "address": "House 1", "area": area, "items": list(items)}

def fails(fn, *a):
    with pytest.raises(ValueError):
        fn(*a)

def test_menu_loaded():
    assert len(core.MENU) == 23

def test_order_total():
    assert core.place_order(order())["total"] == 1500

def test_bad_orders():
    for bad in (order(area="Malir"), order(email="x"), order([{"code": "K4", "qty": 1}]), order([{"code": "M1", "qty": 21}])):
        fails(core.place_order, bad)

def test_no_double_booking():
    a = core.book("A", "a@example.com", "2027-01-05", "19:00", 10)
    assert a["table_no"] == 10
    fails(core.book, "B", "b@example.com", "2027-01-05", "20:00", 10)
    assert core.book("B", "b@example.com", "2027-01-05", "20:30", 10)

def test_past_and_closed():
    fails(core.book, "A", "a@example.com", "2027-01-03", "19:00", 2)
    fails(core.book, "A", "a@example.com", "2027-01-08", "13:00", 2)  # Friday

def test_wrong_order_id():
    fails(core.complain, "ORD-NOPE", "cold")

def test_complaint_and_privacy():
    o = core.place_order(order())
    assert core.complain(o["order_id"], "cold")["status"] == "open"
    fails(core.find_order, o["order_id"], "other@example.com")

def test_cancel():
    o = core.place_order(order())
    assert core.cancel(o["order_id"], o["email"])["status"] == "cancelled"
