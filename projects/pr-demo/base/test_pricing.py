import pytest

from pricing import apply_discount, subtotal


def test_subtotal():
    assert subtotal([{"qty": 2, "price": 10.0}, {"qty": 1, "price": 4.5}]) == 24.5


def test_discount():
    assert apply_discount(200, 10) == 180


def test_discount_bounds():
    with pytest.raises(ValueError):
        apply_discount(100, 120)
