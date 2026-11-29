import json
import tempfile
import unittest
from pathlib import Path

from build import custom_rules

ROOT = Path(__file__).resolve().parents[1]


class CustomRulesTests(unittest.TestCase):
    def test_repo_custom_rules_valid(self):
        files, errors = custom_rules.validate_custom_dir(ROOT / "custom")
        self.assertGreaterEqual(len(files), 2)
        self.assertEqual(errors, [])

    def test_detects_exact_and_suffix_conflicts(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "direct-domains.json").write_text(json.dumps({
                "version": 4,
                "rules": [{"domain_suffix": ["example.com", "foo.org"]}],
            }))
            (d / "proxy-domains.json").write_text(json.dumps({
                "version": 4,
                "rules": [{"domain_suffix": ["example.com", "sub.foo.org"]}],
            }))
            _, errors = custom_rules.validate_custom_dir(d)
            self.assertEqual(len(errors), 2)
            self.assertTrue(any("exact conflict" in e for e in errors))
            self.assertTrue(any("domain_suffix overlap" in e for e in errors))

    def test_rejects_invalid_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "direct-domains.json").write_text(json.dumps({"version": 4, "rules": []}))
            _, errors = custom_rules.validate_custom_dir(d)
            self.assertTrue(errors)


if __name__ == "__main__":
    unittest.main()
