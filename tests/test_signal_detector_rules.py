"""Prompt contract checks for the symptoms most likely to cause false resets.

These tests do not call an LLM; live classification still needs the QA runner.
"""

import unittest

from app.services.session_signal.signal_detector import _DETECTION_PROMPT, _FALLBACK_PROMPT


class DetectorPromptRulesTests(unittest.TestCase):
    def test_detection_prompt_requires_specific_absorption_evidence(self):
        self.assertIn("Use high precision", _DETECTION_PROMPT)
        self.assertIn("products physically bead/repel", _DETECTION_PROMPT)
        self.assertIn("products sit on top\" alone are not enough", _DETECTION_PROMPT)
        self.assertIn("Do not infer buildup from dryness", _DETECTION_PROMPT)

    def test_fallback_prompt_does_not_treat_sitting_on_top_as_absorption_alone(self):
        self.assertIn("products sitting on top alone", _FALLBACK_PROMPT)
        self.assertIn("low porosity", _FALLBACK_PROMPT)

    def test_reset_and_mineral_facts_are_explicitly_separate(self):
        self.assertIn("clarified_recently", _DETECTION_PROMPT)
        self.assertIn("chelated_recently", _DETECTION_PROMPT)
        self.assertIn("mineral_buildup", _DETECTION_PROMPT)
        self.assertIn("Do not infer minerals from dryness, roughness, or GCC residence alone", _DETECTION_PROMPT)

    def test_clarifying_and_chelating_are_distinct_jobs(self):
        self.assertIn("A clarifying wash removes product and sebum residue", _DETECTION_PROMPT)
        self.assertIn("A chelating wash removes mineral deposits", _DETECTION_PROMPT)
        self.assertIn("Do not set this for a clarifying or detox wash", _DETECTION_PROMPT)


if __name__ == "__main__":
    unittest.main()
