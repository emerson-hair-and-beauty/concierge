"""POST /search/products returns the catalogue results (app/chat/search_route.py).

Until 4 December 2026 the route called the catalogue search without `await`, so
every call failed with error 500. The catalogue is replaced by a fake here, so
no index or model is called.

Run from the project root: python -m pytest tests/test_search_route.py
"""
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.chat.search_route import router

FAKE_RESULTS = {"products": [{"id": "cream-1", "metadata": {"name": "Curl Cream"}}]}


async def fake_query_products(query_text, top_k=5, filter=None):
    return FAKE_RESULTS


class SearchRouteTests(unittest.TestCase):
    def test_returns_the_catalogue_results(self):
        app = FastAPI()
        app.include_router(router, prefix="/search")
        with patch("app.core.catalogue.query_products", fake_query_products):
            response = TestClient(app).post("/search/products", json={"query": "curl cream", "top_k": 3})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"results": FAKE_RESULTS})
