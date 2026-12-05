from pricing import apply_discount


class Cart:
    def __init__(self):
        self.items = []

    def add(self, sku, qty, unit_price):
        self.items.append((sku, qty, unit_price))

    def total(self):
        total = 0.0
        for sku, qty, unit_price in self.items:
            price = qty * unit_price
            total += apply_discount(price, qty)
        return round(total, 2)
