"""C-HDR: header trust name, CIK and asset id are explicitly registered non-figures."""

import unittest

from crecredit import handoff


class HeaderIdentifierTests(unittest.TestCase):
    def test_header_trust_names_with_digits_and_hyphens_pass(self):
        # Even without any trailing citation tag, registered header identifiers must pass audit.
        headers = [
            "Trust: Example Trust 2031-7; CIK 8880002; asset L4.02; as-of 2026-10-31",
            "Trust: Synthetic CMBS 2030-C5; CIK 8880003; asset L12; as-of 2026-10-31",
            "Trust: Sample Deal 2029-BNK3; CIK 8880004; asset L9.1; as-of 2026-10-31",
        ]
        for line in headers:
            self.assertEqual(handoff.audit(line, [], []), [], line)


if __name__ == "__main__":
    unittest.main()
