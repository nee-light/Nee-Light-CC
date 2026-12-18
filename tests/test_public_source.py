"""Validate the Client component list and the public contract on a clean checkout."""
import ast
import hashlib
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class PublicSourceTests(unittest.TestCase):
    def test_shared_modules_and_digests(self):
        allowed = set("__init__ address banks game_modules game_vm nlsc_rules protocol resource_crypto resource_fees shop_rules slots wallet".split())
        base = ROOT / "vendor"
        modules = {p.stem for p in (base / "nee_core").glob("*.py")}
        self.assertEqual(modules, allowed)
        inventory = (base / "CORE_SOURCE.sha256").read_text(encoding="utf-8").splitlines()
        self.assertEqual({line[66:] for line in inventory}, {"nee_core/" + k + ".py" for k in modules})
        for line in inventory:
            self.assertEqual(hashlib.sha256((base / line[66:]).read_bytes()).hexdigest(), line[:64])

    def test_all_protocol_imports(self):
        import importlib
        for path in [ROOT / "app.py", *(ROOT / "src/nee_client").glob("*.py")]:
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "nee_core":
                    mod = importlib.import_module(node.module)
                    for symbol in node.names:
                        self.assertTrue(hasattr(mod, symbol.name), (path.name, symbol.name))
