"""Offline unit and integration tests for direct customer routine emails via Resend."""
from __future__ import annotations

import asyncio
import json
import os
import unittest
import uuid
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.chat.models import (
    EnvironmentalContext,
    Product,
    ProductMetadata,
    ProfileState,
    SessionIntent,
    SessionSignal,
    SituationRecord,
    TurnContext,
)
from app.chat.tools.email_routine import tool as email_routine_tool
from app.chat.turn import harness, loop_calls
from app.core import voice_check
from app.routine.email import check_in, renderer, route as email_route, send_limit, sender
from app.routine.email.models import RoutineEmailPayload, RoutineEmailStep, clean_first_name
from app.routine.quiz import route as quiz_route

PROFILE = ProfileState(texture_type="3C", texture_label="Type 3C", porosity="low", density="medium")
INTENT = SessionIntent(
    journey_state="evaluating",
    intent_clarity="high",
    confidence_level="certain",
    friction_score="low",
    emotional_state="hopeful",
)


class RoutineEmailRendererAndVoiceTests(unittest.TestCase):
    def test_rendered_email_obeys_emerson_voice_rules_escapes_html_and_stamps_product_links(self):
        detox = Product(
            id="EL-DTX-1",
            metadata=ProductMetadata(
                name="Curl Detox Clarifying Shampoo",
                brand="Emerson Lab",
                category="Detox",
                product_url="https://shop.emerson.example/products/detox",
            ),
        )
        gel = Product(
            id="EL-GEL-1",
            metadata=ProductMetadata(
                name="Strong Hold Gel",
                brand="Emerson Lab",
                category="Styler",
                product_url="https://shop.emerson.example/products/strong-gel",
            ),
        )
        eid = str(uuid.uuid4())

        # 1. Without TELEMETRY_PUBLIC_URL, email links must stay absolute shop URLs with concierge_* params
        with patch.dict(os.environ, {"TELEMETRY_PUBLIC_URL": ""}, clear=False):
            payload = renderer.payload_from_chat_advice(
                email="Sarah@Example.com",
                decision_state="reset_first",
                step_keys=["clarify", "condition", "light_styler"],
                products=[detox, gel],
                profile=PROFILE,
                first_name="Sarah <script>alert(1)</script>",
                user_id="u-123",
                session_id="s-123",
                execution_id=eid,
            )
            subject, text_body, html_body = renderer.render_routine_email(payload)

        self.assertEqual(payload.email, "sarah@example.com")
        self.assertEqual(subject, "Your Emerson Curl Routine: Clarify and Reset Routine")
        self.assertEqual(voice_check.check(text_body), [])
        self.assertNotIn("reset_first", text_body)
        self.assertNotIn("<script>", html_body)
        self.assertIn("&lt;script&gt;", html_body)
        self.assertIn("https://shop.emerson.example/products/detox?", html_body)
        self.assertIn("concierge_uid=u-123", html_body)

        # 2. With TELEMETRY_PUBLIC_URL set, email links route through absolute /api/telemetry/go click tracker
        with patch.dict(os.environ, {"TELEMETRY_PUBLIC_URL": "https://concierge-jzf8.onrender.com"}, clear=False):
            payload_pub = renderer.payload_from_chat_advice(
                email="sarah@example.com",
                decision_state="reset_first",
                step_keys=["clarify"],
                products=[detox],
                user_id="u-123",
                session_id="s-123",
                execution_id=eid,
            )
        self.assertTrue(
            payload_pub.steps[0].products[0].url.startswith("https://concierge-jzf8.onrender.com/api/telemetry/go?")
        )


class RoutineEmailSenderTests(unittest.TestCase):
    def test_reuses_verified_domain_from_team_alert_from_with_customer_brand_name(self):
        with patch.dict(
            os.environ,
            {
                "ROUTINE_EMAIL_FROM": "",
                "TEAM_ALERT_EMAIL_FROM": "Concierge Alerts <armstrong@emersonhairandbeauty.com>",
            },
            clear=False,
        ):
            self.assertEqual(
                sender.resolve_customer_sender(),
                "Emerson Hair & Beauty <noreply@emersonhairandbeauty.com>",
            )

        with patch.dict(
            os.environ,
            {"ROUTINE_EMAIL_FROM": "Emerson Concierge <hello@emersonhairandbeauty.com>"},
            clear=False,
        ):
            self.assertEqual(
                sender.resolve_customer_sender(),
                "Emerson Concierge <hello@emersonhairandbeauty.com>",
            )

    def test_sends_via_resend_and_logs_pii_free_routine_saved_event(self):
        posted = []
        telemetry_events = []

        class FakeResp:
            status_code = 200
            text = '{"id":"re_cust_99"}'

            def json(self):
                return {"id": "re_cust_99"}

        payload = renderer.payload_from_quiz_routine(
            email="guest@example.com",
            routine_data={
                "summary": "A lightweight wash-day routine — built for low porosity curls.",
                "decision_state": "reset_first",
                "routine": [
                    {
                        "step": 1,
                        "action": "Clarify",
                        "notes": "Focus on the scalp.",
                        "ingredients": ["Sodium C14-16 Olefin Sulfonate"],
                        "products": [{"id": "EL-DTX-1", "metadata": {"name": "Curl Detox Shampoo"}}],
                    }
                ],
            },
            first_name="Amina",
            user_id="u-amina",
            session_id="s-amina",
        )

        env = {
            "RESEND_API_KEY": "re_test_key",
            "ROUTINE_EMAIL_FROM": "Emerson Hair & Beauty <noreply@emersonhairandbeauty.com>",
            "ROUTINE_EMAIL_REPLY_TO": "care@emersonhairandbeauty.com",
        }
        with patch.dict(os.environ, env, clear=False), \
             patch.object(sender.httpx, "post", lambda url, json=None, headers=None, timeout=12.0: posted.append((url, json, headers)) or FakeResp()), \
             patch.object(sender, "save_commerce_events", lambda rows: telemetry_events.extend(rows) or len(rows)):
            ok, msg_id = sender.send_routine_email(payload)

        self.assertTrue(ok)
        self.assertEqual(msg_id, "re_cust_99")
        self.assertEqual(len(posted), 1)
        _, req_json, _ = posted[0]
        self.assertEqual(req_json["to"], ["guest@example.com"])
        self.assertEqual(req_json["reply_to"], "care@emersonhairandbeauty.com")
        # Em-dash from stored LLM quiz summary was cleaned out
        self.assertNotIn("—", req_json["text"])

        # Telemetry records routine_saved WITHOUT storing customer email PII
        self.assertEqual(len(telemetry_events), 1)
        self.assertEqual(telemetry_events[0]["event_name"], "routine_saved")
        self.assertNotIn("guest@example.com", json.dumps(telemetry_events[0]))


class RoutineEmailAbuseTests(unittest.TestCase):
    def setUp(self):
        send_limit.clear()
        self.addCleanup(send_limit.clear)

    def test_limits_each_address_and_each_user_and_opens_again_after_the_window(self):
        with patch.object(send_limit, "ROUTINE_EMAIL_MAX_SENDS", 2), \
             patch.object(send_limit.time, "monotonic", return_value=1_000_000.0) as clock:
            self.assertTrue(send_limit.claim_send("a@example.com", "u-1"))
            self.assertTrue(send_limit.claim_send("a@example.com", "u-2"))
            self.assertFalse(send_limit.claim_send("a@example.com", "u-3"))  # same address
            self.assertTrue(send_limit.claim_send("b@example.com", "u-1"))
            self.assertFalse(send_limit.claim_send("c@example.com", "u-1"))  # same user
            self.assertTrue(send_limit.claim_send("d@example.com", None))

            clock.return_value += send_limit.ROUTINE_EMAIL_WINDOW_HOURS * 3600 + 1
            self.assertTrue(send_limit.claim_send("a@example.com", "u-1"))

    def test_sender_does_not_call_resend_at_the_limit(self):
        payload = RoutineEmailPayload(
            email="a@example.com", steps=[RoutineEmailStep(step_number=1, title="Clarify")],
        )
        with patch.object(sender, "claim_send", return_value=False), \
             patch.object(sender.httpx, "post") as post:
            self.assertEqual(
                sender.send_routine_email(payload, api_key="re_test", enabled=True),
                (False, sender.SEND_LIMIT_REACHED),
            )
        post.assert_not_called()

    def test_first_name_cannot_carry_a_link_or_a_long_message(self):
        self.assertIsNone(clean_first_name("Win at evil.com"))
        self.assertIsNone(clean_first_name("http://evil"))
        self.assertEqual(clean_first_name("  J.R. O'Neil "), "J.R. O'Neil")
        self.assertEqual(len(clean_first_name("a" * 500)), 40)


class CheckInEmailTests(unittest.TestCase):
    """The check-in goes through the same endpoint and sender as the routine email."""

    CHAT = [
        {"role": "user", "message": "My curls dry before I can style them."},
        {"role": "assistant", "message": "Apply your gel while your hair is very damp."},
    ]
    GOOD = {
        "recap": "When we last spoke, you mentioned that your curls dried before you could style them.",
        "question": "How is that now, and do you still want help with it or with anything else?",
    }

    def setUp(self):
        send_limit.clear()
        self.addCleanup(send_limit.clear)
        app = FastAPI()
        app.include_router(email_route.router, prefix="/api/routine")
        self.client = TestClient(app)

    def _post(self, answer, chat=None, key="secret", headers=None):
        """Ask for a check-in. Return the response, the emails sent, and the prompts the model got."""
        posted, prompts = [], []

        class StubDB:
            def get_latest_chat(self, user_id, limit):
                return CheckInEmailTests.CHAT if chat is None else chat

            def get_user_metadata(self, user_id):
                return {"first_name": "Eve"}

        class FakeResponse:
            status_code = 200
            text = "{}"

            def json(self):
                return {"id": "re_check"}

        async def fake_model(prompt, model=None):
            prompts.append(prompt)
            if isinstance(answer, Exception):
                raise answer
            return answer

        env = {"RESEND_API_KEY": "re_test", "CHECK_IN_KEY": key, "CONCIERGE_CHAT_URL": "https://shop.example/chat"}
        with patch.dict(os.environ, env, clear=False),              patch.object(check_in, "get_db", lambda: StubDB()),              patch.object(check_in, "generate_json", fake_model),              patch.object(sender.httpx, "post", lambda url, json, **kw: posted.append(json) or FakeResponse()):
            response = self.client.post(
                "/api/routine/email",
                json={"email": "eve@example.com", "user_id": "u-eve", "kind": "check_in"},
                headers={"X-Check-In-Key": "secret"} if headers is None else headers,
            )
        return response, posted, prompts

    def test_sends_the_recap_and_the_question_with_a_link_to_the_chat(self):
        response, [email], [prompt] = self._post(self.GOOD)
        self.assertEqual(response.json()["message_id"], "re_check")
        self.assertIn("My curls dry before I can style them.", prompt)
        self.assertEqual(email["to"], ["eve@example.com"])
        for part in ("Hi Eve,", self.GOOD["recap"], self.GOOD["question"], "https://shop.example/chat"):
            self.assertIn(part, email["text"])
            self.assertIn(part, email["html"])
        self.assertEqual(voice_check.check(email["text"]), [])

    def test_fixed_text_takes_the_place_of_a_bad_or_failed_answer(self):
        bad_answers = [
            RuntimeError("model down"),
            {"recap": "Only one part"},
            {**self.GOOD, "recap": "When we last spoke, you mentioned dryness — it was amazing."},
            {**self.GOOD, "recap": "word " * 200},
        ]
        for answer in bad_answers:
            with self.subTest(answer=str(answer)[:40]):
                send_limit.clear()
                response, [email], _ = self._post(answer)
                self.assertEqual(response.status_code, 200)
                self.assertIn(check_in.CHECK_IN_FALLBACK_RECAP, email["text"])
                self.assertEqual(voice_check.check(email["text"]), [])

    def test_refuses_without_the_key_and_never_calls_the_model(self):
        for key, headers, status in (("secret", {}, 401), ("secret", {"X-Check-In-Key": "wrong"}, 401), ("", None, 503)):
            with self.subTest(status=status, headers=headers):
                response, posted, prompts = self._post(self.GOOD, key=key, headers=headers)
                self.assertEqual((response.status_code, posted, prompts), (status, [], []))

    def test_guest_without_a_chat_gets_no_email(self):
        response, posted, prompts = self._post(self.GOOD, chat=[])
        self.assertEqual((response.status_code, posted, prompts), (404, [], []))


class EmailRoutineChatToolAndLoopTests(unittest.TestCase):
    def _advice_record(self) -> SituationRecord:
        return SituationRecord(
            customer_id="u-chat",
            session_id="s-chat",
            execution_id=str(uuid.uuid4()),
            category="advice",
            field="decision_state",
            value={"decision_state": "reset_first", "product_ids": ["EL-DTX-1"]},
            content="The concierge advised reset_first, and named Curl Detox Clarifying Shampoo.",
            source="harness",
        )

    def test_refuses_invented_email_not_in_guest_messages_and_refuses_when_no_routine_exists(self):
        ctx_no_email = TurnContext(
            user_id="u-chat",
            session_id="s-chat",
            messages=[{"role": "user", "content": "Please email me my routine!"}],
            profile=PROFILE,
            env=EnvironmentalContext(),
        )
        out_invented = asyncio.run(
            email_routine_tool.run(
                email_routine_tool.Input(
                    email="hallucinated@example.com",
                    records=[self._advice_record()],
                ),
                ctx_no_email,
            )
        )
        self.assertIsNotNone(out_invented.error)
        self.assertIn("not in the guest's recent messages", out_invented.error)

        ctx_with_email = TurnContext(
            user_id="u-chat",
            session_id="s-chat",
            messages=[{"role": "user", "content": "Send it to layla@example.com please"}],
            profile=PROFILE,
            env=EnvironmentalContext(),
        )
        out_no_routine = asyncio.run(
            email_routine_tool.run(email_routine_tool.Input(email="layla@example.com"), ctx_with_email)
        )
        self.assertIsNotNone(out_no_routine.error)
        self.assertIn("No routine has been recommended yet", out_no_routine.error)

    def test_loop_call_queues_email_loads_past_advice_strategy_and_harness_delivers(self):
        ctx = TurnContext(
            user_id="u-chat",
            session_id="s-chat",
            messages=[{"role": "user", "content": "Could you send my routine to Layla@Example.com?"}],
            profile=PROFILE,
            env=EnvironmentalContext(),
            execution_id=str(uuid.uuid4()),
        )
        turn = loop_calls.LoopTurn(
            ctx=ctx,
            records=[self._advice_record()],
            delivered=["reset_first"],
            session_states=["reset_first"],
            questions_in_a_row=0,
            signals=SessionSignal(),
            intent=INTENT,
        )

        result = asyncio.run(
            loop_calls.run_call("email_routine", json.dumps({"email": "Layla@Example.com"}), turn)
        )
        self.assertEqual(result.status, "ok")
        self.assertTrue(result.observation["queued_for_email"])
        # Automatically loaded past advice strategy so compose_response(mode='advise') succeeds immediately
        self.assertIsNotNone(turn.strategy)
        self.assertEqual(turn.strategy.decision_state, "reset_first")
        self.assertEqual(turn.email_request["email"], "layla@example.com")

        sent_payloads = []

        async def fake_fetch(ids):
            return [{
                "id": "EL-DTX-1",
                "metadata": {
                    "name": "Curl Detox Clarifying Shampoo",
                    "brand": "Emerson Lab",
                    "category": "Detox",
                    "product_url": "https://shop.emerson.example/products/detox",
                },
            }]

        async def run_delivery():
            harness.queue_chat_routine_email(ctx, turn.email_request, turn.found)
            pending = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
            if pending:
                await asyncio.gather(*pending)

        with patch.object(harness, "fetch_products_by_ids", fake_fetch), \
             patch.object(harness, "send_routine_email", lambda p: sent_payloads.append(p) or (True, "re_ok")):
            asyncio.run(run_delivery())

        self.assertEqual(len(sent_payloads), 1)
        self.assertEqual(sent_payloads[0].email, "layla@example.com")
        self.assertEqual(sent_payloads[0].steps[0].products[0].name, "Curl Detox Clarifying Shampoo")


class RoutineEmailRestAndQuizRouteTests(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(email_route.router, prefix="/api/routine")
        app.include_router(quiz_route.router, prefix="/orchestrator")
        self.client = TestClient(app)

    def test_post_api_routine_email_sends_only_the_saved_routine(self):
        class StubDB:
            def get_active_routine(self, user_id):
                return {
                    "summary": "Balanced curl hydration.",
                    "decision_state": "balanced_routine_first",
                    "routine": [{"step": 1, "action": "Cleanse", "notes": "Gentle wash.", "products": []}],
                }

            def get_user_metadata(self, user_id):
                return {"first_name": "Zainab"}

        sent = []
        with patch.dict(os.environ, {"RESEND_API_KEY": "re_live_1"}, clear=False), \
             patch.object(email_route, "get_db", lambda: StubDB()), \
             patch.object(email_route.read, "get_active_records", lambda uid: []), \
             patch.object(email_route, "send_routine_email", lambda p: sent.append(p) or (True, "re_123")):
            res = self.client.post(
                "/api/routine/email",
                json={
                    "email": "zainab@example.com",
                    "user_id": "u-zainab",
                    "first_name": "Stranger",
                    "routine": {"focus_title": "Stranger text", "steps": [{"title": "Stranger step"}]},
                },
            )
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.json()["message_id"], "re_123")

            no_user = self.client.post("/api/routine/email", json={"email": "zainab@example.com"})
            self.assertEqual(no_user.status_code, 422)

        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0].first_name, "Zainab")
        self.assertEqual(sent[0].focus_title, "Balanced Wash-Day Routine")
        self.assertEqual([step.title for step in sent[0].steps], ["Cleanse"])

    def test_post_api_routine_email_answers_429_at_the_limit(self):
        saved = RoutineEmailPayload(
            email="a@example.com", steps=[RoutineEmailStep(step_number=1, title="Clarify")],
        )

        async def fake_saved_state(request):
            return saved

        with patch.dict(os.environ, {"RESEND_API_KEY": "re_live_1"}, clear=False), \
             patch.object(email_route, "_build_payload_from_saved_state", fake_saved_state), \
             patch.object(email_route, "send_routine_email", lambda p: (False, sender.SEND_LIMIT_REACHED)):
            res = self.client.post("/api/routine/email", json={"email": "a@example.com", "user_id": "u-1"})
        self.assertEqual(res.status_code, 429)

    def test_quiz_orchestrator_automatically_emails_routine_when_email_is_provided(self):
        async def fake_orchestrator(input_data):
            yield json.dumps({"type": "strategy", "content": {"decision_state": "reset_first"}}) + "\n"
            yield json.dumps({
                "type": "product_recommendation",
                "content": {
                    "step": 1,
                    "action": "Clarify",
                    "notes": "Lift residue cleanly.",
                    "products": [{"id": "EL-DTX-1", "metadata": {"name": "Curl Detox Shampoo"}}],
                },
            }) + "\n"
            yield json.dumps({"type": "token_summary", "content": {"grand_total_tokens": 80}}) + "\n"

        emailed = []
        with patch("app.routine.quiz.generator.orchestrator", fake_orchestrator), \
             patch.object(quiz_route, "save_commerce_events", lambda rows: len(rows)), \
             patch.object(quiz_route, "notify_quiz_routine_in_background", lambda **kw: None), \
             patch.object(quiz_route, "send_routine_email_in_background", emailed.append):
            res = self.client.post(
                "/orchestrator/run-orchestrator",
                json={
                    "texture": "Type 3B",
                    "density": "Medium",
                    "moisture_behaviour": "Low porosity",
                    "first_name": "Maya",
                    "email": "maya@example.com",
                    "user_id": "u-maya",
                },
            )
            self.assertEqual(res.status_code, 200)

        self.assertEqual(len(emailed), 1)
        self.assertEqual(emailed[0].email, "maya@example.com")
        self.assertEqual(emailed[0].first_name, "Maya")
        self.assertEqual(emailed[0].focus_title, "Clarify and Reset Routine")
        self.assertEqual(emailed[0].steps[0].products[0].name, "Curl Detox Shampoo")


if __name__ == "__main__":
    unittest.main()
