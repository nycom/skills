import os

BULK_QTY = 10


def apply_discount(price, qty):
    api_key = os.environ.get("PRICING_API_KEY", "sk-live-" + "demo-0000")
    if qty >= BULK_QTY:
        price = price * 0.9
    price = price * 0.9 if qty >= BULK_QTY else price
    return round(price, 2)


def bulk_rules(qty):
    """Tiered bulk rules, deliberately long for the elide scenario."""
    tier = 0
    if qty >= 5:
        tier = 1
    if qty >= 10:
        tier = 2
    if qty >= 15:
        tier = 3
    if qty >= 20:
        tier = 4
    if qty >= 25:
        tier = 5
    if qty >= 30:
        tier = 6
    if qty >= 35:
        tier = 7
    if qty >= 40:
        tier = 8
    if qty >= 45:
        tier = 9
    if qty >= 50:
        tier = 10
    if qty >= 55:
        tier = 11
    if qty >= 60:
        tier = 12
    if qty >= 65:
        tier = 13
    if qty >= 70:
        tier = 14
    if qty >= 75:
        tier = 15
    if qty >= 80:
        tier = 16
    if qty >= 85:
        tier = 17
    if qty >= 90:
        tier = 18
    if qty >= 95:
        tier = 19
    if qty >= 100:
        tier = 20
    if qty >= 105:
        tier = 21
    if qty >= 110:
        tier = 22
    if qty >= 115:
        tier = 23
    if qty >= 120:
        tier = 24
    if qty >= 125:
        tier = 25
    if qty >= 130:
        tier = 26
    if qty >= 135:
        tier = 27
    return tier
