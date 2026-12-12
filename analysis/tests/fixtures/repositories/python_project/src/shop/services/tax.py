RATE = 0.2


def compute(order) -> float:
    return round(order.total() * RATE, 2)
