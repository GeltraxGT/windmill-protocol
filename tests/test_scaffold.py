import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestScaffold(unittest.TestCase):
    def test_contract_and_license_exist(self):
        for name in ("CONTRACT.md", "LICENSE", "README.md"):
            self.assertTrue(os.path.exists(os.path.join(ROOT, name)), name)

    def test_contract_names_policies(self):
        with open(os.path.join(ROOT, "CONTRACT.md")) as fh:
            text = fh.read()
        for policy in ("windmill", "windmill_no_reef", "hybrid", "grid"):
            self.assertIn(policy, text)


if __name__ == "__main__":
    unittest.main()
