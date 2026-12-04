"""The tools keep the rules that let one tool break without breaking the others.

docs/REBUILD_PLAN.md, section 8.2:

1. A tool imports only app.core, app.chat.models, app.chat.knowledge,
   app.chat.situation.read, and the files in its own folder. It never imports
   another tool.
2. A tool does not write to the database. So it never imports
   app.chat.situation.write, the turn code, or the Supabase client.

The test reads the imports of every file in each tool folder. It also checks the
contract: each tool folder has a tool.py with its own Input and Output models
and an async run(), and the registry lists it.
"""
import ast
import inspect
import unittest
from pathlib import Path

from pydantic import BaseModel

from app.chat.tools.registry import TOOLS

TOOLS_DIR = Path(__file__).resolve().parents[2] / "app" / "chat" / "tools"

ALLOWED = ("app.core", "app.chat.models", "app.chat.knowledge", "app.chat.situation.read")
# app.core.supabase is the raw client. A tool that holds it can write.
FORBIDDEN = ("app.core.supabase",)


def _tool_folders() -> list[Path]:
    return sorted(p for p in TOOLS_DIR.iterdir() if (p / "__init__.py").exists())


def _imports(path: Path) -> list[str]:
    """Every absolute module that the file imports, with the name for `from x import y`."""
    names = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names += [f"{node.module}.{alias.name}" for alias in node.names]
    return names


def _breaks_a_rule(module: str, own_package: str) -> bool:
    if not module.startswith("app."):
        return False
    if module.startswith(FORBIDDEN):
        return True
    return not (module.startswith(own_package) or module.startswith(ALLOWED))


class ToolBoundaryTests(unittest.TestCase):
    def test_each_tool_imports_only_what_the_rules_allow(self):
        for folder in _tool_folders():
            own_package = f"app.chat.tools.{folder.name}."
            for path in sorted(folder.glob("*.py")):
                for module in _imports(path):
                    with self.subTest(file=f"{folder.name}/{path.name}", imports=module):
                        self.assertFalse(_breaks_a_rule(module, own_package))

    def test_each_tool_folder_follows_the_contract(self):
        for folder in _tool_folders():
            with self.subTest(tool=folder.name):
                self.assertTrue((folder / "tool.py").exists())
                self.assertIn(folder.name, TOOLS)
                tool = TOOLS[folder.name]
                module = f"app.chat.tools.{folder.name}.tool"
                # Its own models: defined in its tool.py, not borrowed from elsewhere.
                self.assertEqual((tool.input_model.__module__, tool.input_model.__name__), (module, "Input"))
                self.assertEqual((tool.output_model.__module__, tool.output_model.__name__), (module, "Output"))
                self.assertTrue(issubclass(tool.input_model, BaseModel))
                self.assertTrue(issubclass(tool.output_model, BaseModel))
                self.assertTrue(inspect.iscoroutinefunction(tool.run) or inspect.isasyncgenfunction(tool.run))

    def test_the_check_catches_a_broken_rule(self):
        own = "app.chat.tools.search_products."
        self.assertTrue(_breaks_a_rule("app.chat.tools.detect_signals.signal_detector.SIGNAL_NAMES", own))
        self.assertTrue(_breaks_a_rule("app.chat.situation.write", own))
        self.assertTrue(_breaks_a_rule("app.chat.turn.harness", own))
        self.assertTrue(_breaks_a_rule("app.core.supabase.get_supabase", own))
        self.assertFalse(_breaks_a_rule("app.chat.situation.read", own))
        self.assertFalse(_breaks_a_rule("app.chat.tools.search_products.stock_check", own))
