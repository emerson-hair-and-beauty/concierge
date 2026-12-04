"""Which alerts the rules give for a signal snapshot and a climate (alert_rules.evaluate).

These were the scenarios of an interactive script that wrote to Supabase. The
rules are pure code, so the scenarios now check them offline. The repeat check
(an alert that was sent does not fire again) needs Supabase. It is in the live
test, tests/test_alerts_e2e.py.

Run from the project root: python -m pytest tests/test_alert_rules.py
"""
import unittest

from app.tracking.alerts.alert_rules import evaluate

EMPTY_SNAPSHOT = {
    "absorption_blocked": False,
    "hold_loss": False,
    "breakage_active": False,
    "buildup_present": False,
    "coated_feel": False,
}

# (label, snapshot, climate, expected alert types)
CASES = [
    ("Dubai summer, no filtration, buildup signal",
     {**EMPTY_SNAPSHOT, "buildup_present": True},
     {"temp_c": 38.0, "humidity": 75, "in_ac": False, "country": "UAE", "has_filtration": False},
     {"buildup_filtration_check", "sweat_high_humidity", "hard_water_cleansing"}),
    ("Dubai winter indoors, AC on, breakage signal",
     {**EMPTY_SNAPSHOT, "breakage_active": True},
     {"temp_c": 16.0, "humidity": 40, "in_ac": True, "country": "UAE", "has_filtration": False},
     {"breakage_protein_check", "sweat_dry_ac_cold", "hard_water_cleansing"}),
    ("Mild climate, filtered water, absorption + hold loss",
     {**EMPTY_SNAPSHOT, "absorption_blocked": True, "hold_loss": True},
     {"temp_c": 22.0, "humidity": 55, "in_ac": False, "country": "UK", "has_filtration": True},
     {"absorption_clarify", "hold_loss_protein"}),
    ("Empty snapshot, no climate data",
     EMPTY_SNAPSHOT,
     {},
     set()),
]


class AlertRuleTests(unittest.TestCase):
    def test_cases(self):
        for label, snapshot, climate, expected in CASES:
            with self.subTest(label):
                self.assertEqual({a.alert_type for a in evaluate(snapshot, **climate)}, expected)
