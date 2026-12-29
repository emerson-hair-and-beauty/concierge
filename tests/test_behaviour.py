"""The behaviour manifest stays the one place for what shapes how the AI behaves.

The folder app/core/behaviour/ holds the models, the limits, the switches, the
voice rules and every prompt of the chat and the quiz, one file for each part.
These tests fail when:

- a module keeps its own copy of a text or a setting, not the manifest's,
- a name is in two files of the manifest,
- a long prompt text appears in the chat or quiz code outside the manifest,
- a file of the manifest imports from the app, which would make imports go in a circle.

The check for a long text is a safety net, not a proof: a text under
LONG_TEXT characters can slip past it. Every prompt today is longer.
"""
import ast
import importlib
import pkgutil
import unittest
from collections import defaultdict
from pathlib import Path

import app.core.behaviour as manifest

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "app" / "core" / "behaviour"

# The code that the manifest covers.
COVERED = [
    ROOT / "app" / "chat",
    ROOT / "app" / "routine" / "quiz",
    ROOT / "app" / "routine" / "email",
    ROOT / "app" / "tracking" / "telemetry",
]

# Knowledge files: data that the prompts use, kept with its own code (see
# app/core/behaviour/__init__.py).
KNOWLEDGE = {
    ROOT / "app" / "chat" / "knowledge" / "decision_states.py",
    ROOT / "app" / "chat" / "knowledge" / "blog.py",
    ROOT / "app" / "routine" / "quiz" / "classifier.py",
}

# A text this long, outside a docstring, is a prompt.
LONG_TEXT = 200

# (module, the name in the module, the name in the manifest)
TAKEN_FROM_THE_MANIFEST = [
    ("app.core.llm", "DETECTOR_MODEL", "DETECTOR_MODEL"),
    ("app.core.llm", "WRITER_MODEL", "WRITER_MODEL"),
    ("app.core.llm", "LOOP_MODEL", "LOOP_MODEL"),
    ("app.core.llm", "SERVICE_TIER", "SERVICE_TIER"),
    ("app.core.llm", "DETECTOR_EFFORT", "DETECTOR_EFFORT"),
    ("app.chat.tools.detect_signals.signal_detector", "SIGNAL_MODEL", "SIGNAL_MODEL"),
    ("app.chat.tools.detect_signals.signal_detector", "SIGNAL_EFFORT", "SIGNAL_EFFORT"),
    ("app.core.llm", "THESIS_MODEL", "THESIS_MODEL"),
    ("app.chat.route", "CONCIERGE_ENGINE", "CONCIERGE_ENGINE"),
    ("app.chat.tools.get_history.profile", "DEFAULT_COUNTRY", "DEFAULT_COUNTRY"),
    ("app.chat.turn.system_prompt", "LOOP_SYSTEM_PROMPT", "LOOP_SYSTEM_PROMPT"),
    ("app.chat.turn.system_prompt", "LOOP_TURN_MESSAGE", "LOOP_TURN_MESSAGE"),
    ("app.chat.turn.system_prompt", "LOOP_MUST_ADVISE", "LOOP_MUST_ADVISE"),
    ("app.chat.turn.system_prompt", "LOOP_NO_MORE_QUESTIONS", "LOOP_NO_MORE_QUESTIONS"),
    ("app.chat.turn.system_prompt", "LOOP_CHOICE_DUE", "LOOP_CHOICE_DUE"),
    ("app.chat.turn.system_prompt", "LOOP_AFTER_BREAK", "LOOP_AFTER_BREAK"),
    ("app.chat.situation.read", "CHAT_BREAK_HOURS", "CHAT_BREAK_HOURS"),
    ("app.chat.turn.loop", "MAX_STEPS", "LOOP_MAX_STEPS"),
    ("app.chat.turn.loop", "FIRST_WORD_SECONDS", "LOOP_FIRST_WORD_SECONDS"),
    ("app.chat.turn.loop", "RECENT_DAYS", "RECENT_DAYS"),
    ("app.chat.turn.loop_calls", "MAX_QUESTIONS", "MAX_QUESTIONS"),
    ("app.chat.turn.loop_calls", "LOOP_TOOL_DESCRIPTIONS", "LOOP_TOOL_DESCRIPTIONS"),
    ("app.chat.turn.loop_calls", "LOOP_LEAD_IN_FIELD", "LOOP_LEAD_IN_FIELD"),
    ("app.chat.turn.loop_calls", "LOOP_QUESTION_FIELD", "LOOP_QUESTION_FIELD"),
    ("app.chat.turn.loop_calls", "LOOP_ASKED_FOR_PRODUCTS_FIELD", "LOOP_ASKED_FOR_PRODUCTS_FIELD"),
    ("app.chat.turn.loop_calls", "LOOP_DECISION_STATES_FIELD", "LOOP_DECISION_STATES_FIELD"),
    ("app.chat.turn.loop_calls", "ROUTINE_CHOICE_QUESTION", "ROUTINE_CHOICE_QUESTION"),
    ("app.chat.turn.loop_calls", "ROUTINE_STEPS_ONLY_OPTION", "ROUTINE_STEPS_ONLY_OPTION"),
    ("app.chat.turn.loop", "ROUTINE_CHOICE_QUESTION", "ROUTINE_CHOICE_QUESTION"),
    ("app.chat.turn.loop", "ROUTINE_WITH_PRODUCTS_OPTION", "ROUTINE_WITH_PRODUCTS_OPTION"),
    ("app.chat.turn.loop", "ROUTINE_STEPS_ONLY_OPTION", "ROUTINE_STEPS_ONLY_OPTION"),
    ("app.chat.turn.harness", "CHAT_HISTORY", "CHAT_HISTORY"),
    ("app.chat.tools.detect_signals.tool", "WINDOW", "SIGNAL_WINDOW"),
    ("app.chat.tools.detect_signals.signal_detector", "DETECTION_PROMPT", "SIGNAL_DETECTION_PROMPT"),
    ("app.chat.tools.detect_signals.signal_detector", "FALLBACK_PROMPT", "SIGNAL_FALLBACK_PROMPT"),
    ("app.chat.tools.detect_signals.signal_detector", "QUOTES_FORMAT", "SIGNAL_QUOTES_FORMAT"),
    ("app.chat.tools.detect_signals.signal_detector", "KNOWN_FORMAT", "SIGNAL_KNOWN_FORMAT"),
    ("app.chat.tools.detect_signals.intent_detector", "INTENT_PROMPT", "INTENT_PROMPT"),
    ("app.chat.tools.generate_thesis.clarification_generator", "CLARIFICATION_PROMPT", "CLARIFICATION_PROMPT"),
    ("app.chat.tools.generate_thesis.thesis_reasoner", "THESIS_PROMPT", "THESIS_PROMPT"),
    ("app.chat.tools.generate_thesis.thesis_reasoner", "MAX_QUESTIONS", "MAX_QUESTIONS"),
    ("app.chat.tools.generate_thesis.thesis_reasoner", "THESIS_CLARIFY", "THESIS_CLARIFY"),
    ("app.chat.tools.retrieve_evidence.reader", "READER_SYSTEM_PROMPT", "READER_SYSTEM_PROMPT"),
    ("app.chat.tools.retrieve_evidence.reader", "MAX_STEPS", "READER_MAX_STEPS"),
    ("app.chat.tools.retrieve_evidence.reader", "READ_SECONDS", "READER_READ_SECONDS"),
    ("app.chat.tools.retrieve_evidence.reader", "REPORT_SECONDS", "READER_REPORT_SECONDS"),
    ("app.chat.tools.retrieve_evidence.reader", "READER_FIELD_DESCRIPTIONS", "READER_FIELD_DESCRIPTIONS"),
    ("app.chat.tools.retrieve_evidence.reader", "EVIDENCE_MODEL", "EVIDENCE_MODEL"),
    ("app.chat.tools.retrieve_evidence.reader", "EVIDENCE_EFFORT", "EVIDENCE_EFFORT"),
    ("scripts.catalogue.build_blog_map", "BLOG_MAP_PROMPT", "BLOG_MAP_PROMPT"),
    ("scripts.catalogue.build_blog_map", "BLOG_MAP_MODEL", "BLOG_MAP_MODEL"),
    ("scripts.catalogue.build_blog_map", "BLOG_MAP_EFFORT", "BLOG_MAP_EFFORT"),
    ("app.chat.tools.compose_response.tool", "RECENT_MESSAGES", "WRITER_RECENT_MESSAGES"),
    ("app.chat.tools.compose_response.response_composer", "_COMPOSER_PROMPT", "WRITER_PROMPT"),
    ("app.chat.tools.compose_response.response_composer", "_VOICE_BLOCK", "WRITER_VOICE_BLOCK"),
    ("app.chat.tools.compose_response.response_composer", "_TONE_INSTRUCTIONS", "WRITER_TONE_INSTRUCTIONS"),
    ("app.chat.tools.compose_response.response_composer", "_HANDOVER_NOTES", "WRITER_HANDOVER_NOTES"),
    ("app.chat.tools.compose_response.response_composer", "_ROUTINE_STEPS_SECTION", "WRITER_ROUTINE_STEPS_SECTION"),
    ("app.chat.tools.summarize_profile.tool", "PROFILE_SUMMARY_MODEL", "PROFILE_SUMMARY_MODEL"),
    ("app.chat.tools.summarize_profile.tool", "PROFILE_SUMMARY_SECONDS", "PROFILE_SUMMARY_SECONDS"),
    ("app.chat.tools.summarize_profile.tool", "PROFILE_SUMMARY_PROMPT", "PROFILE_SUMMARY_PROMPT"),
    ("app.chat.tools.summarize_profile.tool", "PROFILE_SUMMARY_TEMPLATE", "PROFILE_SUMMARY_TEMPLATE"),
    ("app.chat.turn.profile_check", "PROFILE_SUMMARY_QUESTION", "PROFILE_SUMMARY_QUESTION"),
    ("app.chat.turn.profile_check", "PROFILE_CONFIRM_OPTION", "PROFILE_CONFIRM_OPTION"),
    ("app.chat.turn.profile_check", "PROFILE_CHANGED_OPTION", "PROFILE_CHANGED_OPTION"),
    ("app.chat.turn.profile_check", "PROFILE_WHAT_CHANGED", "PROFILE_WHAT_CHANGED"),
    ("app.chat.tools.update_curl_profile.tool", "WINDOW", "SIGNAL_WINDOW"),
    ("app.chat.tools.email_routine.tool", "WINDOW", "SIGNAL_WINDOW"),
    ("app.routine.email.sender", "ROUTINE_EMAIL_ENABLED", "ROUTINE_EMAIL_ENABLED"),
    ("app.routine.email.route", "ROUTINE_EMAIL_ENABLED", "ROUTINE_EMAIL_ENABLED"),
    ("app.routine.quiz.route", "ROUTINE_EMAIL_ENABLED", "ROUTINE_EMAIL_ENABLED"),
    ("app.routine.email.send_limit", "ROUTINE_EMAIL_MAX_SENDS", "ROUTINE_EMAIL_MAX_SENDS"),
    ("app.routine.email.send_limit", "ROUTINE_EMAIL_WINDOW_HOURS", "ROUTINE_EMAIL_WINDOW_HOURS"),
    ("app.routine.email.check_in", "CHECK_IN_MODEL", "CHECK_IN_MODEL"),
    ("app.routine.email.check_in", "CHECK_IN_CHAT_MESSAGES", "CHECK_IN_CHAT_MESSAGES"),
    ("app.routine.email.check_in", "CHECK_IN_SECONDS", "CHECK_IN_SECONDS"),
    ("app.routine.email.check_in", "CHECK_IN_MAX_WORDS", "CHECK_IN_MAX_WORDS"),
    ("app.routine.email.check_in", "CHECK_IN_PROMPT", "CHECK_IN_PROMPT"),
    ("app.routine.email.check_in", "CHECK_IN_FALLBACK_RECAP", "CHECK_IN_FALLBACK_RECAP"),
    ("app.routine.email.check_in", "CHECK_IN_FALLBACK_QUESTION", "CHECK_IN_FALLBACK_QUESTION"),
    ("app.routine.email.renderer", "CHECK_IN_SUBJECT", "CHECK_IN_SUBJECT"),
    ("app.routine.email.renderer", "CHECK_IN_CLOSING", "CHECK_IN_CLOSING"),
    ("app.routine.email.renderer", "CHECK_IN_BUTTON", "CHECK_IN_BUTTON"),
    ("app.routine.quiz.routine_prompt", "ROUTINE_PROMPT", "ROUTINE_PROMPT"),
    ("app.routine.quiz.create_recommendations", "QUIZ_PRODUCT_QUERY", "QUIZ_PRODUCT_QUERY"),
    ("app.routine.quiz.create_recommendations", "PRODUCTS_PER_STEP", "QUIZ_PRODUCTS_PER_STEP"),
    ("scripts.review.tone_rules", "DASHES", "DASHES"),
    ("scripts.review.tone_rules", "_CATEGORIES", "VOICE_RULE_CATEGORIES"),
    ("app.core.voice_check", "DASHES", "DASHES"),
    ("app.core.voice_check", "_CATEGORIES", "VOICE_RULE_CATEGORIES"),
    ("app.chat.route", "TELEMETRY_ENABLED", "TELEMETRY_ENABLED"),
    ("app.tracking.telemetry.models", "TELEMETRY_EVENT_BATCH_LIMIT", "TELEMETRY_EVENT_BATCH_LIMIT"),
    ("app.tracking.telemetry.models", "TELEMETRY_MAX_EMERGENT_THEMES", "TELEMETRY_MAX_EMERGENT_THEMES"),
    ("app.tracking.telemetry.tagger", "TELEMETRY_MODEL", "TELEMETRY_MODEL"),
    ("app.tracking.telemetry.tagger", "TELEMETRY_EFFORT", "TELEMETRY_EFFORT"),
    ("app.tracking.telemetry.tagger", "TELEMETRY_WINDOW", "TELEMETRY_WINDOW"),
    ("app.tracking.telemetry.tagger", "TELEMETRY_TAGGER_PROMPT", "TELEMETRY_TAGGER_PROMPT"),
    ("app.tracking.telemetry.klaviyo_sync", "TELEMETRY_KLAVIYO_SYNC", "TELEMETRY_KLAVIYO_SYNC"),
    ("app.tracking.telemetry.team_alerts", "TEAM_ALERTS_ENABLED", "TEAM_ALERTS_ENABLED"),
    ("app.tracking.telemetry.team_alerts", "TEAM_ALERT_DEDUPE_CACHE_SIZE", "TEAM_ALERT_DEDUPE_CACHE_SIZE"),
    ("app.routine.quiz.route", "TELEMETRY_ENABLED", "TELEMETRY_ENABLED"),
    ("scripts.telemetry.backfill_and_report", "TELEMETRY_WINDOW", "TELEMETRY_WINDOW"),
]


def _module_path(module: str) -> Path:
    folder = ROOT / module.replace(".", "/")
    return folder / "__init__.py" if folder.is_dir() else folder.with_suffix(".py")


def _manifest_files() -> dict:
    """Each file of the manifest, by its module name."""
    return {info.name: importlib.import_module(info.name)
            for info in pkgutil.walk_packages(manifest.__path__, manifest.__name__ + ".")}


def _homes() -> dict:
    """Each name of the manifest, and the files that set it."""
    homes = defaultdict(list)
    for module_name, module in _manifest_files().items():
        for name in _assigned_at_top(_module_path(module_name)):
            homes[name].append(module_name)
    return homes


def _from_the_manifest(name: str):
    [home] = _homes()[name]
    return getattr(importlib.import_module(home), name)


def _assigned_at_top(path: Path) -> set:
    """The names that the module sets itself, at the top level."""
    names = set()
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign):
            names |= {t.id for t in node.targets if isinstance(t, ast.Name)}
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
    return names


def _long_texts(path: Path) -> list:
    """Each long text in the file that is not a docstring: (line, the start of the text)."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                docstrings.add(id(first.value))
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            text = node.value
        elif isinstance(node, ast.JoinedStr):
            text = "".join(v.value for v in node.values if isinstance(v, ast.Constant))
        else:
            continue
        if len(text) >= LONG_TEXT:
            found.append((node.lineno, text[:60]))
    return found


class BehaviourManifestTests(unittest.TestCase):
    def test_each_module_takes_its_texts_and_settings_from_the_manifest(self):
        for module, local, name in TAKEN_FROM_THE_MANIFEST:
            with self.subTest(module=module, name=local):
                self.assertIs(getattr(importlib.import_module(module), local), _from_the_manifest(name))
                # A number is the same object even in a copy, so also check that the module does not set it.
                self.assertNotIn(local, _assigned_at_top(_module_path(module)))

    def test_each_name_is_in_one_file_of_the_manifest(self):
        homes = _homes()
        self.assertGreater(len(homes), 60)
        self.assertEqual({name: files for name, files in homes.items() if len(files) > 1}, {})

    def test_no_prompt_text_outside_the_manifest(self):
        for root in COVERED:
            for path in sorted(root.rglob("*.py")):
                if path in KNOWLEDGE:
                    continue
                with self.subTest(file=str(path.relative_to(ROOT))):
                    self.assertEqual(_long_texts(path), [], "move this text to a file in app/core/behaviour/")

    def test_the_check_finds_a_prompt_in_code(self):
        sample = ROOT / "tests" / "_behaviour_sample.py"
        sample.write_text(f'"""A docstring is not a prompt."""\nPROMPT = "{"word " * 50}"\n', encoding="utf-8")
        try:
            self.assertEqual([line for line, _ in _long_texts(sample)], [2])
        finally:
            sample.unlink()

    def test_the_manifest_imports_nothing_from_the_app(self):
        # Every part of the app imports the manifest, so the manifest must import none of them.
        for path in sorted(MANIFEST.rglob("*.py")):
            with self.subTest(file=str(path.relative_to(ROOT))):
                tree = ast.parse(path.read_text(encoding="utf-8"))
                imported = [a.name for node in ast.walk(tree) if isinstance(node, ast.Import) for a in node.names]
                imported += [node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
                imported += ["(a relative import)" for node in ast.walk(tree)
                             if isinstance(node, ast.ImportFrom) and node.level]
                self.assertEqual([n for n in imported if n.startswith(("app", "scripts", "("))], [])
