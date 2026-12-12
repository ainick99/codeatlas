"""Billing."""

import json
import logging

import requests

import shop.models as models
from shop.services import tax
from ..models import Order

logger = logging.getLogger(__name__)


def charge(order: Order) -> str:
    amount = order.total() + tax.compute(order)
    if amount <= 0:
        return json.dumps({"status": "free"})
    receipt = models.Order(lines=[amount])
    requests.post("https://payments.invalid/charge", json={"amount": amount})
    return json.dumps({"status": "charged", "lines": len(receipt.lines)})
