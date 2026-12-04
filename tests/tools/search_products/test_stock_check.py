"""
The stock check removes sold-out products, and never removes a product without a clear answer.

Why: a guest must not get a product they cannot buy. But a slow or blocked shop must
not empty the product list either, so a product without a clear answer stays.

Run from the project root: python -m pytest tests/tools/search_products/test_stock_check.py
"""
import asyncio
import unittest
from unittest.mock import patch

from app.chat.tools.search_products import stock_check


def product(sku):
    return {"id": sku, "metadata": {"sku": sku, "product_url": f"https://shop.example/products/{sku}"}}


ANSWERS = {"IN-1": True, "OUT-1": False, "NO-ANSWER": None, "IN-2": True}


async def fake_check(client, p):
    return ANSWERS[p["id"]]


DATA = {"available": True, "variants": [{"sku": "A-8OZ", "available": False}, {"sku": "A-2OZ", "available": True}]}

class StockCheckTests(unittest.TestCase):
    def test_sold_out_removed_no_answer_kept_order_kept(self):
        with patch.object(stock_check, "_check", fake_check):
            kept = [p["id"] for p in asyncio.run(stock_check.in_stock([product(s) for s in ANSWERS]))]
        self.assertEqual(kept, ["IN-1", "NO-ANSWER", "IN-2"])

    def test_the_size_with_the_sku_decides(self):
        self.assertFalse(stock_check._available(DATA, "A-8OZ"))

    def test_another_size_of_the_same_product_is_in_stock(self):
        self.assertTrue(stock_check._available(DATA, "A-2OZ"))

    def test_no_size_with_the_sku_the_whole_product_decides(self):
        self.assertTrue(stock_check._available(DATA, "OTHER"))
