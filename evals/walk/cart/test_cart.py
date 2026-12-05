from cart import Cart


def test_bulk_discount():
    cart = Cart()
    cart.add("widget", 10, 10.0)
    assert cart.total() == 90.0


def test_small_order():
    cart = Cart()
    cart.add("widget", 2, 10.0)
    assert cart.total() == 20.0


def test_bad_price():
    from pricing import apply_discount
    assert apply_discount("12", 10) == 10.8
