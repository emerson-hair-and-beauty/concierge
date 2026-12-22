"""Offline unit and integration tests for the telemetry & ecosystem tracking module."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import os
import unittest
import uuid
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.chat import route as chat_route
from app.chat.turn import harness
from app.routine.quiz import route as quiz_route
from app.tracking.telemetry import attribution, klaviyo_sync, route, store, tagger, team_alerts
from app.tracking.telemetry.models import (
    CommerceOrderRecord,
    ConversationTelemetryRecord,
    ThemeClassification,
    normalize_slug,
    scrub_pii,
)
from scripts.telemetry import backfill_and_report


def _shopify_hmac(body: bytes, secret: str) -> str:
    return base64.b64encode(hmac.new(secret.encode("utf-8"), body, hashlib.sha256).digest()).decode("utf-8")


class ThemeClassificationAndTaggerTests(unittest.TestCase):
    def test_normalizes_taxonomy_emergent_slugs_and_scrubs_pii(self):
        raw = {
            "primary_job": "refresh_between_washes",
            "secondary_jobs": ["refresh_between_washes", "how_to_use", "unknown_job", "compare_products"],
            "context_tags": ["humidity_climate", "hard_water", "invented_tag"],
            "emergent_themes": ["Day 3 Gel Cast!", "Satin Bonnet Sleep", "day-3-gel-cast", "Fourth Extra Slug", "x"],
            "topic_summary": "Email sarah@example.com or call +971 50 123 4567 about day-3 curls",
            "unmet_need": True,
            "gap_type": "catalog_gap",
            "gap_detail": "Travel-size silk bonnet for +971501234567",
        }
        parsed = ThemeClassification.from_raw(raw)

        self.assertEqual(parsed.primary_job, "refresh_between_washes")
        self.assertEqual(parsed.secondary_jobs, ["how_to_use", "compare_products"])
        self.assertEqual(parsed.context_tags, ["humidity_climate", "hard_water"])
        self.assertEqual(parsed.emergent_themes, ["day_3_gel_cast", "satin_bonnet_sleep", "fourth_extra_slug"])
        self.assertNotIn("sarah@example.com", parsed.topic_summary)
        self.assertNotIn("123 4567", parsed.topic_summary)
        self.assertNotIn("501234567", parsed.gap_detail)
        self.assertEqual(parsed.gap_type, "catalog_gap")

    def test_slug_and_pii_helpers(self):
        self.assertEqual(normalize_slug("  Kids' Fragrance-Free Detangler!! "), "kids_fragrance_free_detangler")
        self.assertEqual(normalize_slug("ab"), "")
        self.assertEqual(scrub_pii("Contact me@domain.co.uk please"), "Contact [redacted] please")

    def test_save_conversation_telemetry_upserts_by_primary_key_id(self):
        eid = str(uuid.uuid4())
        upserts = []

        class StubTable:
            def upsert(self, row, **kwargs):
                upserts.append((row, kwargs))
                return self

            def execute(self):
                return None

        class StubClient:
            def table(self, name):
                return StubTable()

        live_rec = ConversationTelemetryRecord(
            execution_id=eid, user_id="u1", session_id="s1", primary_job="build_routine"
        )
        backfill_rec = ConversationTelemetryRecord(
            user_id="u1", session_id="s1", turn_index=2, primary_job="how_to_use", source="backfill"
        )
        with patch.object(store, "_telemetry_supabase", lambda: StubClient()):
            self.assertTrue(store.save_conversation_telemetry(live_rec))
            self.assertTrue(store.save_conversation_telemetry(backfill_rec))
            self.assertTrue(store.save_conversation_telemetry(backfill_rec))

        self.assertEqual(upserts[0][0]["id"], eid)
        self.assertEqual(upserts[0][1]["on_conflict"], "id")
        # Backfill deterministic UUID5 matches across retries
        self.assertEqual(upserts[1][0]["id"], upserts[2][0]["id"])
        self.assertEqual(upserts[1][1]["on_conflict"], "id")

    def test_tagger_degrades_gracefully_when_llm_fails(self):
        async def broken_llm(*args, **kwargs):
            raise RuntimeError("LLM timeout")

        with patch.object(tagger, "generate_json", broken_llm):
            result = asyncio.run(
                tagger.classify_turn_themes([{"role": "user", "content": "How do I use curl gel?"}])
            )
        self.assertEqual(result.primary_job, "other")
        self.assertFalse(result.unmet_need)


class KlaviyoSyncSafetyTests(unittest.TestCase):
    def _sample_record(self) -> ConversationTelemetryRecord:
        return ConversationTelemetryRecord(
            execution_id=str(uuid.uuid4()),
            user_id="user-1",
            session_id="sess-1",
            primary_job="troubleshoot_problem",
            context_tags=["hard_water", "humidity_climate"],
            emergent_themes=["chelating_frequency"],
            topic_summary="Chelating wash schedule for Dubai tap water",
            decision_state="reset_first",
            active_signals=["buildup_present"],
            products_shown=["prod-chelate-1"],
        )

    def test_refuses_without_consent_or_identity_or_private_key(self):
        record = self._sample_record()
        posts = []

        with patch.object(klaviyo_sync, "_post_klaviyo", lambda *a, **k: posts.append(a)):
            # 1. No marketing_consent
            self.assertFalse(
                klaviyo_sync.sync_theme_to_klaviyo(
                    record,
                    {"email": "guest@example.com", "marketing_consent": False},
                    api_key="pk_test_123",
                    enabled=True,
                )
            )
            # 2. Consent true, but neither email nor phone
            self.assertFalse(
                klaviyo_sync.sync_theme_to_klaviyo(
                    record,
                    {"first_name": "Layla", "marketing_consent": True},
                    api_key="pk_test_123",
                    enabled=True,
                )
            )
            # 3. Public key instead of pk_ private key
            self.assertFalse(
                klaviyo_sync.sync_theme_to_klaviyo(
                    record,
                    {"email": "guest@example.com", "marketing_consent": True},
                    api_key="PUBLIC",
                    enabled=True,
                )
            )
            # 4. Feature switch disabled
            self.assertFalse(
                klaviyo_sync.sync_theme_to_klaviyo(
                    record,
                    {"email": "guest@example.com", "marketing_consent": True},
                    api_key="pk_test_123",
                    enabled=False,
                )
            )

        self.assertEqual(posts, [])

    def test_sends_profile_list_and_event_when_consented(self):
        record = self._sample_record()
        calls = []

        class FakeResp:
            def json(self):
                return {"data": {"id": "klav-prof-99"}}

        def fake_post(url, payload, key, timeout=10.0):
            calls.append((url, payload, key))
            return FakeResp()

        with patch.dict(os.environ, {"KLAVIYO_LIST_ID": "LIST123"}, clear=False), \
             patch.object(klaviyo_sync, "_post_klaviyo", fake_post):
            ok = klaviyo_sync.sync_theme_to_klaviyo(
                record,
                {"phone": "971 50 555 0199", "first_name": "Noor", "marketing_consent": "true"},
                api_key="pk_live_abc",
                enabled=True,
            )

        self.assertTrue(ok)
        self.assertEqual(len(calls), 3)
        profile_url, profile_payload, _ = calls[0]
        list_url, list_payload, _ = calls[1]
        event_url, event_payload, _ = calls[2]

        self.assertTrue(profile_url.endswith("/profile-import"))
        self.assertEqual(profile_payload["data"]["attributes"]["phone_number"], "+971505550199")
        self.assertEqual(
            profile_payload["data"]["attributes"]["properties"]["Hair Concerns"],
            ["Product buildup"],
        )
        self.assertIn("/lists/LIST123/relationships/profiles", list_url)
        self.assertEqual(list_payload["data"][0]["id"], "klav-prof-99")
        self.assertTrue(event_url.endswith("/events"))
        self.assertEqual(
            event_payload["data"]["attributes"]["metric"]["data"]["attributes"]["name"],
            "Concierge Theme Detected",
        )
        self.assertEqual(
            event_payload["data"]["attributes"]["properties"]["emergent_themes"],
            ["chelating_frequency"],
        )

    def test_syncs_commerce_events_to_klaviyo_metrics(self):
        calls = []

        def fake_post(url, payload, key, timeout=10.0):
            calls.append((url, payload))
            return None

        event_row = {
            "id": str(uuid.uuid4()),
            "event_name": "product_viewed",
            "surface": "advisor_chat",
            "product_id": "EL-DTX-1",
            "product_name": "Curl Detox Clarifying Shampoo",
            "category": "Detox",
            "session_id": "s-99",
        }

        with patch.object(klaviyo_sync, "_post_klaviyo", fake_post):
            ok = klaviyo_sync.sync_commerce_event_to_klaviyo(
                event_row,
                {"email": "consented@example.com", "marketing_consent": True},
                api_key="pk_live_abc",
                enabled=True,
            )

        self.assertTrue(ok)
        self.assertEqual(len(calls), 1)
        _, payload = calls[0]
        self.assertEqual(
            payload["data"]["attributes"]["metric"]["data"]["attributes"]["name"],
            "Concierge Product Viewed",
        )
        self.assertEqual(
            payload["data"]["attributes"]["properties"]["product_id"],
            "EL-DTX-1",
        )


class TelemetryRoutesAndShopifyBridgeTests(unittest.TestCase):
    def setUp(self):
        test_app = FastAPI()
        test_app.include_router(route.router, prefix="/api/telemetry")
        test_app.include_router(chat_route.router, prefix="/api/advisor")
        self.client = TestClient(test_app)

    def test_events_endpoint_accepts_json_and_beacon_text_plain_and_rejects_unknown_event(self):
        saved_batches = []
        eid = str(uuid.uuid4())
        ev_id = str(uuid.uuid4())
        payload = {
            "surface": "advisor_chat",
            "user_id": "u-42",
            "session_id": "s-42",
            "execution_id": eid,
            "events": [
                {
                    "id": ev_id,
                    "name": "product_viewed",
                    "product_id": "EL-DTX-1",
                    "product_name": "Curl Detox Clarifying Shampoo",
                    "category": "Detox",
                }
            ],
        }

        with patch.object(route, "persist_and_sync_commerce_events", saved_batches.append):
            # Send as text/plain to simulate navigator.sendBeacon
            resp = self.client.post(
                "/api/telemetry/events",
                content=json.dumps(payload),
                headers={"Content-Type": "text/plain"},
            )
            self.assertEqual(resp.status_code, 202)

            bad = self.client.post(
                "/api/telemetry/events",
                json={"surface": "app", "events": [{"name": "typo_unknown_event"}]},
            )
            self.assertEqual(bad.status_code, 422)

        self.assertEqual(len(saved_batches), 1)
        row = saved_batches[0][0]
        self.assertEqual(row["id"], ev_id)
        self.assertEqual(row["event_name"], "product_viewed")
        self.assertEqual(row["product_id"], "EL-DTX-1")
        self.assertEqual(row["execution_id"], eid)

    def test_signed_go_redirect_logs_click_and_blocks_open_redirects(self):
        eid = str(uuid.uuid4())
        cards = attribution.stamp_product_cards(
            [{"id": "EL-GEL-1", "name": "Strong Hold Gel", "category": "Styler", "url": "https://shop.emerson.example/products/strong-gel"}],
            user_id="u-7",
            session_id="s-7",
            execution_id=eid,
        )
        tracking_url = cards[0]["tracking_url"]
        self.assertTrue(tracking_url.startswith("/api/telemetry/go?"))
        self.assertIn("concierge_uid=u-7", cards[0]["url"])

        recorded_clicks = []
        with patch.object(route, "persist_and_sync_commerce_events", recorded_clicks.append):
            res = self.client.get(tracking_url, follow_redirects=False)
            self.assertEqual(res.status_code, 302)
            location = res.headers["location"]
            self.assertTrue(location.startswith("https://shop.emerson.example/products/strong-gel?"))
            self.assertIn("concierge_uid=u-7", location)
            self.assertIn(f"concierge_eid={eid}", location)

            # Tampered target URL without valid signature MUST be rejected (no open redirect!)
            evil = self.client.get(
                "/api/telemetry/go?target=https://evil.attacker.example/login&sig=deadbeef",
                follow_redirects=False,
            )
            self.assertEqual(evil.status_code, 400)

        self.assertEqual(len(recorded_clicks), 1)
        self.assertEqual(recorded_clicks[0][0]["event_name"], "product_clicked")
        self.assertEqual(recorded_clicks[0][0]["product_id"], "EL-GEL-1")

    def test_handle_redirect_uses_shopify_store_url_and_fails_cleanly_when_missing(self):
        with patch.dict(os.environ, {"SHOPIFY_STORE_URL": ""}, clear=False):
            missing = self.client.get("/api/telemetry/go?handle=curl-detox", follow_redirects=False)
            self.assertEqual(missing.status_code, 503)

        recorded = []
        with patch.dict(os.environ, {"SHOPIFY_STORE_URL": "https://emersonhair.example"}, clear=False), \
             patch.object(route, "persist_and_sync_commerce_events", recorded.append):
            ok = self.client.get(
                "/api/telemetry/go?handle=curl-detox&uid=u-1&sid=s-1&product_id=EL-DTX-1",
                follow_redirects=False,
            )
            self.assertEqual(ok.status_code, 302)
            self.assertTrue(
                ok.headers["location"].startswith("https://emersonhair.example/products/curl-detox?")
            )
        self.assertEqual(len(recorded), 1)

    def test_advisor_chat_route_passes_telemetry_switch_to_stream_turn(self):
        captured_kwargs = {}

        async def fake_open_turn(user_id, session_id, message):
            return [{"role": "user", "content": message}]

        async def fake_stream_turn(*args, **kwargs):
            captured_kwargs.update(kwargs)
            yield json.dumps({"type": "content", "content": "Hello!"}) + "\n"

        with patch.object(harness, "open_turn", fake_open_turn), \
             patch.object(harness, "stream_turn", fake_stream_turn):
            resp = self.client.post(
                "/api/advisor/chat/stream",
                json={"user_id": "u-route", "session_id": "s-route", "message": "Hi"},
            )
            self.assertEqual(resp.status_code, 200)

        self.assertEqual(captured_kwargs.get("record_telemetry"), chat_route.TELEMETRY_ENABLED)

    def test_shopify_orders_paid_webhook_verifies_hmac_and_extracts_deterministic_attribution(self):
        secret = "shpss_test_webhook_secret"
        eid = str(uuid.uuid4())
        order_payload = {
            "id": 987654321,
            "currency": "AED",
            "total_price": "145.00",
            "processed_at": "2026-12-15T12:00:00Z",
            "note_attributes": [
                {"name": "_concierge_user_id", "value": "u-buyer"},
                {"name": "_concierge_session_id", "value": "s-buyer"},
                {"name": "_concierge_surface", "value": "advisor_chat"},
            ],
            "line_items": [
                {
                    "id": 111,
                    "product_id": 55501,
                    "variant_id": 66601,
                    "sku": "EL-DTX-1",
                    "title": "Curl Detox Clarifying Shampoo",
                    "quantity": 2,
                    "price": "72.50",
                    "properties": [
                        {"name": "_concierge_execution_id", "value": eid},
                    ],
                }
            ],
        }
        raw = json.dumps(order_payload).encode("utf-8")
        valid_sig = _shopify_hmac(raw, secret)

        saved_orders = []
        saved_events = []
        klaviyo_synced = []

        with patch.dict(os.environ, {"SHOPIFY_WEBHOOK_SECRET": secret}, clear=False), \
             patch.object(route, "save_commerce_order", lambda o: saved_orders.append(o) or True), \
             patch.object(route, "save_commerce_events", lambda rows: saved_events.append(rows) or len(rows)), \
             patch.object(route, "sync_commerce_events_klaviyo_only", klaviyo_synced.append):
            bad_sig = self.client.post(
                "/api/telemetry/webhooks/shopify/orders-paid",
                content=raw,
                headers={
                    "X-Shopify-Hmac-Sha256": "invalid",
                    "X-Shopify-Topic": "orders/paid",
                },
            )
            self.assertEqual(bad_sig.status_code, 401)

            ok1 = self.client.post(
                "/api/telemetry/webhooks/shopify/orders-paid",
                content=raw,
                headers={
                    "X-Shopify-Hmac-Sha256": valid_sig,
                    "X-Shopify-Topic": "orders/paid",
                    "X-Shopify-Webhook-Id": "wh-1",
                },
            )
            ok2 = self.client.post(
                "/api/telemetry/webhooks/shopify/orders-paid",
                content=raw,
                headers={
                    "X-Shopify-Hmac-Sha256": valid_sig,
                    "X-Shopify-Topic": "orders/paid",
                    "X-Shopify-Webhook-Id": "wh-1",
                },
            )
            self.assertEqual(ok1.status_code, 200)
            self.assertEqual(ok2.status_code, 200)

        self.assertEqual(len(saved_orders), 2)
        self.assertEqual(saved_orders[0].order_id, "987654321")
        self.assertEqual(saved_orders[0].user_id, "u-buyer")
        self.assertEqual(saved_orders[0].execution_id, eid)
        # Duplicate webhook deliveries produce identical deterministic commerce_event UUIDs
        self.assertEqual(saved_events[0][0]["id"], saved_events[1][0]["id"])
        self.assertEqual(saved_events[0][0]["event_name"], "order_paid")
        self.assertEqual(saved_events[0][0]["quantity"], 2)

    def test_summary_endpoints_require_bearer_token_and_aggregate_themes_and_conversions(self):
        telemetry_rows = [
            {
                "user_id": "u1",
                "session_id": "s1",
                "primary_job": "troubleshoot_problem",
                "context_tags": ["hard_water", "humidity_climate"],
                "emergent_themes": ["chelating_wash_frequency"],
                "active_signals": ["buildup_present"],
                "products_shown": ["EL-DTX-1"],
                "unmet_need": False,
            },
            {
                "user_id": "u2",
                "session_id": "s2",
                "primary_job": "product_recommendation",
                "context_tags": ["kids_hair", "fragrance_or_allergy"],
                "emergent_themes": ["toddler_tear_free_detangler"],
                "active_signals": [],
                "products_shown": [],
                "unmet_need": True,
                "gap_type": "catalog_gap",
                "gap_detail": "Kids fragrance-free tear-free detangler spray",
            },
        ]
        commerce_rows = [
            {"event_name": "product_shown", "surface": "advisor_chat", "session_id": "s1", "product_id": "EL-DTX-1", "product_name": "Curl Detox Shampoo"},
            {"event_name": "product_clicked", "surface": "advisor_chat", "session_id": "s1", "product_id": "EL-DTX-1", "product_name": "Curl Detox Shampoo"},
            {"event_name": "order_paid", "surface": "shop", "session_id": "s1", "product_id": "EL-DTX-1", "product_name": "Curl Detox Shampoo", "quantity": 1},
        ]

        with patch.dict(os.environ, {"TELEMETRY_ADMIN_TOKEN": "top-secret-admin"}, clear=False), \
             patch.object(route, "fetch_conversation_telemetry", lambda days: telemetry_rows), \
             patch.object(route, "fetch_commerce_events", lambda days: commerce_rows), \
             patch.object(route, "fetch_commerce_orders", lambda days: [{"order_id": "1001"}]):
            unauthorized = self.client.get("/api/telemetry/summary")
            self.assertEqual(unauthorized.status_code, 401)

            authorized = self.client.get(
                "/api/telemetry/summary?days=14",
                headers={"Authorization": "Bearer top-secret-admin"},
            )
            self.assertEqual(authorized.status_code, 200)
            body = authorized.json()

        self.assertEqual(body["overview"]["tagged_turns"], 2)
        self.assertEqual(body["overview"]["turns_outside_clinical_signals"], 1)
        self.assertEqual(body["overview"]["unmet_need_turns"], 1)
        self.assertEqual(body["overview"]["attributed_orders"], 1)
        self.assertEqual(body["unmet_gaps"][0]["gap_type"], "catalog_gap")
        self.assertEqual(body["product_funnel"]["products"][0]["purchased"], 1)
        purchased_themes = {c["theme"] for c in body["theme_conversions"] if c["sessions_purchased"] == 1}
        self.assertIn("hard_water", purchased_themes)
        self.assertIn("chelating_wash_frequency", purchased_themes)


class HarnessTelemetryIntegrationTests(unittest.TestCase):
    def test_stream_turn_with_telemetry_stamps_cards_logs_shown_and_tags_turn_in_background(self):
        class StubDB:
            def __init__(self):
                self.saved_messages = []

            def get_user_metadata(self, user_id):
                return {"location": "Dubai, UAE", "email": "sara@example.com", "marketing_consent": True}

            def append_chat_message(self, session_id, role, content, user_id=None):
                self.saved_messages.append((role, content))

        db = StubDB()
        saved_turns = []
        saved_telemetry = []
        saved_commerce = []
        synced_klaviyo = []

        async def fake_engine(ctx, recorder):
            recorder.note("detect_signals", {"signals": {"buildup_present": True}, "intent": {}})
            recorder.note("build_strategy", {"decision_state": "reset_first"})
            yield json.dumps({"type": "content", "content": "Start with Curl Detox Clarifying Shampoo."}) + "\n"
            yield json.dumps({
                "type": "products",
                "content": [{
                    "id": "EL-DTX-1",
                    "name": "Curl Detox Clarifying Shampoo",
                    "brand": "Emerson Lab",
                    "category": "Detox",
                    "primary_focus": "clarifying",
                    "url": "https://shop.emerson.example/products/detox",
                    "image": "https://img.example/detox.png",
                }],
            }) + "\n"

        async def fake_tagger_llm(prompt, model=None, effort=None):
            return {
                "primary_job": "troubleshoot_problem",
                "secondary_jobs": ["product_recommendation"],
                "context_tags": ["hard_water"],
                "emergent_themes": ["dubai_hard_water_reset"],
                "topic_summary": "Clarifying hard-water residue from curls",
                "unmet_need": False,
                "gap_type": "none",
                "gap_detail": "",
            }

        async def run_turn():
            streamed = []
            async for line in harness.stream_turn(
                "u-live",
                "s-live",
                [{"role": "user", "content": "My curls feel heavy from Dubai tap water."}],
                engine=fake_engine,
                engine_name="loop",
                record_telemetry=True,
            ):
                streamed.append(json.loads(line))
            pending = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
            if pending:
                await asyncio.gather(*pending)
            return streamed

        from app.tracking.alerts import alert_service

        with patch.object(harness, "get_db", lambda: db), \
             patch.object(harness, "save_turn_in_background", saved_turns.append), \
             patch.object(alert_service, "filter_unsent", lambda uid, alerts: []), \
             patch.object(tagger, "generate_json", fake_tagger_llm), \
             patch.object(attribution, "save_commerce_events", lambda rows: saved_commerce.extend(rows) or len(rows)), \
             patch.object(attribution, "save_conversation_telemetry", lambda rec: saved_telemetry.append(rec) or True), \
             patch.object(attribution, "sync_theme_to_klaviyo", lambda rec, meta: synced_klaviyo.append((rec, meta)) or True):
            events = asyncio.run(run_turn())

        product_events = [e for e in events if e["type"] == "products"]
        self.assertEqual(len(product_events), 1)
        card = product_events[0]["content"][0]
        self.assertIn("tracking_url", card)
        self.assertIn("concierge_uid=u-live", card["url"])

        self.assertEqual(len(saved_commerce), 1)
        self.assertEqual(saved_commerce[0]["event_name"], "product_shown")
        self.assertEqual(saved_commerce[0]["product_id"], "EL-DTX-1")

        self.assertEqual(len(saved_telemetry), 1)
        rec = saved_telemetry[0]
        self.assertEqual(rec.primary_job, "troubleshoot_problem")
        self.assertEqual(rec.context_tags, ["hard_water"])
        self.assertEqual(rec.emergent_themes, ["dubai_hard_water_reset"])
        self.assertEqual(rec.decision_state, "reset_first")
        self.assertEqual(rec.active_signals, ["buildup_present"])
        self.assertEqual(rec.products_shown, ["EL-DTX-1"])
        self.assertEqual(rec.execution_id, saved_turns[0]["id"])
        self.assertEqual(len(synced_klaviyo), 1)


class BackfillAndReportCliTests(unittest.TestCase):
    def test_extracts_session_turns_backfills_and_renders_markdown(self):
        rows = [
            {"session_id": "s-hist", "user_id": "u-hist", "role": "user", "content": "Do you have anything for swimming curls?", "created_at": "2026-12-10T10:00:00Z"},
            {"session_id": "s-hist", "user_id": "u-hist", "role": "assistant", "content": "Rinse before and chelate after pool days.", "created_at": "2026-12-10T10:00:05Z"},
            {"session_id": "s-hist", "user_id": "u-hist", "role": "user", "content": "Is that safe for my 6 year old?", "created_at": "2026-12-10T10:01:00Z"},
        ]
        turns = backfill_and_report.extract_session_turns(rows)
        self.assertEqual(len(turns), 2)
        self.assertEqual(turns[0]["turn_index"], 1)
        self.assertEqual(turns[0]["messages"][-1]["role"], "assistant")
        self.assertEqual(turns[1]["turn_index"], 2)
        self.assertEqual(turns[1]["messages"][-1]["content"], "Is that safe for my 6 year old?")

        async def fake_llm(prompt, model=None, effort=None):
            return {
                "primary_job": "product_recommendation",
                "context_tags": ["swimming_chlorine", "kids_hair"],
                "emergent_themes": ["pool_chlorine_kids_care"],
                "topic_summary": "Pool chlorine protection for a child's curls",
                "unmet_need": True,
                "gap_type": "catalog_gap",
                "gap_detail": "Dedicated kids swim pre-rinse spray",
            }

        with patch.object(tagger, "generate_json", fake_llm):
            records = asyncio.run(backfill_and_report.backfill_turns(turns, persist=False))

        self.assertEqual(len(records), 2)
        self.assertEqual(records[0].source, "backfill")
        overview = store.build_overview_report([r.to_db_row() for r in records], [], [], days=14)
        md = backfill_and_report.format_markdown_report(overview)
        self.assertIn("Emerson Concierge Telemetry Report (Last 14 Days)", md)
        self.assertIn("`pool_chlorine_kids_care`", md)
        self.assertIn("Dedicated kids swim pre-rinse spray", md)


class TeamUsageEmailAlertTests(unittest.TestCase):
    def setUp(self):
        team_alerts.reset_dedupe_cache()

    def tearDown(self):
        team_alerts.reset_dedupe_cache()

    def _first_turn_record(self, session_id: str = "sess-new-1") -> ConversationTelemetryRecord:
        return ConversationTelemetryRecord(
            execution_id=str(uuid.uuid4()),
            user_id="guest-88",
            session_id=session_id,
            primary_job="product_recommendation",
            secondary_jobs=["ingredient_question"],
            context_tags=["kids_hair", "fragrance_or_allergy"],
            emergent_themes=["tear_free_kids_detangler"],
            topic_summary="Looking for a fragrance-free <script>alert(1)</script> detangler",
            decision_state="scalp_calm_first",
            active_signals=["scalp_sensitivity"],
            products_shown=["AIA-DIS-1"],
            unmet_need=True,
            gap_type="catalog_gap",
            gap_detail="Dedicated kids tear-free detangler spray",
        )

    def test_resend_transport_sends_once_per_new_session_and_escapes_html(self):
        sent_payloads = []

        class FakeResendResp:
            status_code = 200
            text = '{"id":"re_msg_1"}'

            def json(self):
                return {"id": "re_msg_1"}

        def fake_post(url, json=None, headers=None, timeout=10.0):
            sent_payloads.append((url, json, headers))
            return FakeResendResp()

        env = {
            "TEAM_ALERT_EMAIL_TO": "ops@emerson.example, founder@emerson.example",
            "TEAM_ALERT_EMAIL_FROM": "Concierge <alerts@emerson.example>",
            "RESEND_API_KEY": "re_live_12345",
        }
        rec = self._first_turn_record("sess-alpha-123")

        with patch.dict(os.environ, env, clear=False), \
             patch.object(team_alerts.httpx, "post", fake_post):
            # Turn 1 sends the alert
            self.assertTrue(
                team_alerts.notify_new_chat_session(rec, is_first_turn=True, location="Dubai, UAE")
            )
            # Duplicate Turn 1 for same session_id is suppressed
            self.assertFalse(
                team_alerts.notify_new_chat_session(rec, is_first_turn=True, location="Dubai, UAE")
            )
            # Turn 2+ (is_first_turn=False) never sends a new-session alert
            self.assertFalse(
                team_alerts.notify_new_chat_session(
                    self._first_turn_record("sess-beta-456"), is_first_turn=False
                )
            )

        self.assertEqual(len(sent_payloads), 1)
        url, payload, headers = sent_payloads[0]
        self.assertEqual(url, team_alerts.RESEND_EMAILS_URL)
        self.assertEqual(headers["Authorization"], "Bearer re_live_12345")
        self.assertEqual(payload["to"], ["ops@emerson.example", "founder@emerson.example"])
        self.assertIn("[Unmet Gap]", payload["subject"])
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", payload["html"])
        self.assertNotIn("<script>", payload["html"])
        self.assertIn("Dedicated kids tear-free detangler spray", payload["text"])

    def test_smtp_transport_delivers_product_click_and_order_paid_with_deduplication(self):
        sent_messages = []
        logins = []
        starttls_calls = []

        class FakeSMTP:
            def __init__(self, host, port, timeout=10.0):
                self.host = host
                self.port = port

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def starttls(self, context=None):
                starttls_calls.append(True)

            def login(self, user, password):
                logins.append((user, password))

            def send_message(self, msg):
                sent_messages.append(msg)

        env = {
            "TEAM_ALERT_EMAIL_PROVIDER": "smtp",
            "TEAM_ALERT_EMAIL_TO": "team@emerson.example",
            "TEAM_ALERT_SMTP_HOST": "smtp.emerson.example",
            "TEAM_ALERT_SMTP_PORT": "587",
            "TEAM_ALERT_SMTP_USER": "alerts@emerson.example",
            "TEAM_ALERT_SMTP_PASSWORD": "secret-smtp-password",
            "RESEND_API_KEY": "",
        }
        click_detox = {
            "id": str(uuid.uuid4()),
            "event_name": "product_clicked",
            "surface": "advisor_chat",
            "user_id": "u-10",
            "session_id": "s-10",
            "product_id": "EL-DTX-1",
            "product_name": "Curl Detox Clarifying Shampoo",
        }
        click_gel = {
            **click_detox,
            "id": str(uuid.uuid4()),
            "product_id": "EL-GEL-1",
            "product_name": "Strong Hold Curl Gel",
        }
        order = CommerceOrderRecord(
            order_id="500900",
            webhook_id="wh-500900",
            user_id="u-10",
            session_id="s-10",
            surface="advisor_chat",
            total_price=145.0,
            currency="AED",
            line_items=[{"title": "Curl Detox Clarifying Shampoo", "sku": "EL-DTX-1", "quantity": 2}],
        )

        with patch.dict(os.environ, env, clear=False), \
             patch.object(team_alerts.smtplib, "SMTP", FakeSMTP):
            self.assertTrue(team_alerts.notify_product_clicked(click_detox))
            # Duplicate click on same product in same session is deduplicated
            self.assertFalse(team_alerts.notify_product_clicked(click_detox))
            # Clicking a different product in same session alerts
            self.assertTrue(team_alerts.notify_product_clicked(click_gel))
            # Attributed paid order alerts once per order_id
            self.assertTrue(team_alerts.notify_order_paid(order))
            self.assertFalse(team_alerts.notify_order_paid(order))

        self.assertEqual(len(sent_messages), 3)
        self.assertEqual(len(starttls_calls), 3)
        self.assertEqual(logins[0], ("alerts@emerson.example", "secret-smtp-password"))
        subjects = [str(m["Subject"]) for m in sent_messages]
        self.assertIn("[Concierge] Product clicked: Curl Detox Clarifying Shampoo (advisor_chat)", subjects)
        self.assertIn("[Concierge] Product clicked: Strong Hold Curl Gel (advisor_chat)", subjects)
        self.assertIn("[Concierge] Attributed order #500900 (145.00 AED)", subjects)

    def test_email_transport_error_never_raises_to_caller(self):
        def broken_post(*args, **kwargs):
            raise ConnectionError("Resend unreachable")

        env = {
            "TEAM_ALERT_EMAIL_TO": "team@emerson.example",
            "RESEND_API_KEY": "re_live_12345",
        }
        with patch.dict(os.environ, env, clear=False), \
             patch.object(team_alerts.httpx, "post", broken_post):
            ok = team_alerts.notify_new_chat_session(
                self._first_turn_record("sess-fail-safe"), is_first_turn=True
            )
        self.assertFalse(ok)

    def test_quiz_orchestrator_route_logs_shown_products_and_triggers_team_alert(self):
        quiz_app = FastAPI()
        quiz_app.include_router(quiz_route.router, prefix="/orchestrator")
        client = TestClient(quiz_app)

        async def fake_orchestrator(input_data):
            yield json.dumps({"type": "status", "content": "Processing..."}) + "\n"
            yield json.dumps({
                "type": "product_recommendation",
                "content": {
                    "step": 1,
                    "action": "Clarify",
                    "products": [
                        {"id": "EL-DTX-1", "metadata": {"name": "Curl Detox Shampoo", "category": "Detox"}}
                    ],
                },
            }) + "\n"
            yield json.dumps({"type": "token_summary", "content": {"grand_total_tokens": 100}}) + "\n"

        saved_commerce = []
        quiz_alerts = []

        with patch("app.routine.quiz.generator.orchestrator", fake_orchestrator), \
             patch.object(quiz_route, "save_commerce_events", lambda rows: saved_commerce.extend(rows) or len(rows)), \
             patch.object(quiz_route, "notify_quiz_routine_in_background", lambda **kw: quiz_alerts.append(kw)):
            resp = client.post(
                "/orchestrator/run-orchestrator",
                json={
                    "texture": "Type 3C",
                    "density": "Medium",
                    "moisture_behaviour": "Low porosity",
                    "concerns": ["buildup_present"],
                    "hair_goals": ["definition"],
                    "location": "Dubai, UAE",
                    "user_id": "u-quiz-1",
                },
            )
            self.assertEqual(resp.status_code, 200)

        self.assertEqual(len(saved_commerce), 1)
        self.assertEqual(saved_commerce[0]["surface"], "quiz")
        self.assertEqual(saved_commerce[0]["product_id"], "EL-DTX-1")
        self.assertEqual(len(quiz_alerts), 1)
        self.assertEqual(quiz_alerts[0]["texture"], "Type 3C")
        self.assertEqual(quiz_alerts[0]["step_names"], ["Clarify"])
        self.assertEqual(quiz_alerts[0]["product_names"], ["Curl Detox Shampoo"])

    def test_resend_403_multi_recipient_fallback_and_admin_test_endpoint(self):
        attempts = []

        class Resp:
            def __init__(self, code, body):
                self.status_code = code
                self.text = body

            def json(self):
                return json.loads(self.text)

        def fake_post(url, json=None, headers=None, timeout=10.0):
            sender = json.get("from") or ""
            to_list = json.get("to") or []
            attempts.append((sender, list(to_list)))
            if "emersonhairandbeauty.com" in sender:
                return Resp(403, '{"message":"The emersonhairandbeauty.com domain is not verified."}')
            if len(to_list) > 1:
                return Resp(403, '{"message":"You can only send testing emails to your own email address"}')
            if to_list == ["owner@emerson.example"]:
                return Resp(200, '{"id":"re_owner_ok"}')
            return Resp(403, '{"message":"Not verified recipient"}')

        diag_app = FastAPI()
        diag_app.include_router(route.router, prefix="/api/telemetry")
        client = TestClient(diag_app)

        env = {
            "TELEMETRY_ADMIN_TOKEN": "diag-token",
            "TEAM_ALERT_EMAIL_TO": "owner@emerson.example, teammate@emerson.example",
            "TEAM_ALERT_EMAIL_FROM": "Concierge Alerts <armstrong@emersonhairandbeauty.com>",
            "RESEND_API_KEY": "re_live_12345",
        }
        with patch.dict(os.environ, env, clear=False), \
             patch.object(team_alerts.httpx, "post", fake_post):
            res = client.post(
                "/api/telemetry/alerts/test",
                headers={"Authorization": "Bearer diag-token"},
            )
            self.assertEqual(res.status_code, 200)
            body = res.json()

        self.assertTrue(body["sent"])
        self.assertIn("unverified_domain_fallback_to_onboarding", body["last_delivery"]["detail"])
        self.assertIn("partial (1/2 delivered", body["last_delivery"]["detail"])
        self.assertEqual(len(attempts), 4)


if __name__ == "__main__":
    unittest.main()
