from shop.models import Order
from shop.services.billing import charge


def test_charge_free_order():
    assert charge(Order()) == '{"status": "free"}'
