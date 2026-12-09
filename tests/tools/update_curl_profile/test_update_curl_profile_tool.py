"""update_curl_profile: validates profile edits against guest quotes and builder options."""
import asyncio
import unittest

from app.chat.models import EnvironmentalContext, ProfileState, TurnContext
from app.chat.tools.update_curl_profile import tool as update_curl_profile

PROFILE = ProfileState(texture_type="3A", texture_label="Loose curls", porosity="mixed", density="medium")
CTX = TurnContext(
    "guest-1",
    "chat-1",
    [
        {"role": "assistant", "content": "What has changed? Tell me in your own words."},
        {
            "role": "user",
            "content": "My scalp gets oily now, I moved to Dubai and added a water filter, and my porosity is low.",
        },
    ],
    PROFILE,
    EnvironmentalContext(),
)


class UpdateCurlProfileToolTests(unittest.TestCase):
    def test_normalizes_valid_builder_options_and_sets_uae_location_for_emirate(self):
        inp = update_curl_profile.Input(updates=[
            {"field": "scalp", "value": "oily", "quote": "My scalp gets oily now"},
            {"field": "emirate", "value": "dubai", "quote": "moved to Dubai"},
            {"field": "has_filtration", "value": "yes", "quote": "added a water filter"},
            {"field": "moisture_behaviour", "value": "low", "quote": "my porosity is low"},
        ])
        out = asyncio.run(update_curl_profile.run(inp, CTX))

        self.assertIsNone(out.error)
        self.assertEqual(out.metadata_patch, {
            "scalp": "Oily",
            "emirate": "Dubai",
            "location": "United Arab Emirates",
            "has_filtration": "Yes, I have filtration",
            "moisture_behaviour": "Low Porosity",
        })
        self.assertEqual([(u.field, u.value) for u in out.applied], [
            ("scalp", "Oily"),
            ("emirate", "Dubai"),
            ("has_filtration", "Yes, I have filtration"),
            ("moisture_behaviour", "Low Porosity"),
        ])

    def test_normalizes_hair_goals_by_code_or_label(self):
        ctx = TurnContext(
            "guest-1",
            "chat-1",
            [{"role": "user", "content": "My goals are scalp health and moisture retention."}],
            PROFILE,
            EnvironmentalContext(),
        )
        inp = update_curl_profile.Input(updates=[{
            "field": "hair_goals",
            "value": ["Scalp health", "Moisture retention"],
            "quote": "scalp health and moisture retention",
        }])
        out = asyncio.run(update_curl_profile.run(inp, ctx))
        self.assertIsNone(out.error)
        self.assertEqual(out.metadata_patch, {"hair_goals": ["scalp_health", "moisture"]})

    def test_rejects_a_quote_not_in_the_guest_messages(self):
        inp = update_curl_profile.Input(updates=[{
            "field": "scalp",
            "value": "Sensitive",
            "quote": "my scalp stings after every wash",
        }])
        out = asyncio.run(update_curl_profile.run(inp, CTX))
        self.assertEqual(out.applied, [])
        self.assertIn("not in the guest's recent messages", out.error)

    def test_rejects_a_value_outside_the_builder_options_and_lists_allowed_options(self):
        ctx = TurnContext(
            "guest-1",
            "chat-1",
            [{"role": "user", "content": "My scalp is combination."}],
            PROFILE,
            EnvironmentalContext(),
        )
        inp = update_curl_profile.Input(updates=[{
            "field": "scalp",
            "value": "Combination",
            "quote": "My scalp is combination",
        }])
        out = asyncio.run(update_curl_profile.run(inp, ctx))
        self.assertEqual(out.applied, [])
        self.assertIn("Oily, Dry, Balanced, Sensitive", out.error)
