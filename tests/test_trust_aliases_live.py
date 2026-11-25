"""Live check of trust aliases against SEC (online only)."""

import json
import os
import unittest

from crecredit import contact, sec_http, trusts
from crecredit.errors import UserStop


class TrustAliasesLiveTests(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("CRE_CREDIT_ONLINE") == "1", "CRE_CREDIT_ONLINE not set")
    def test_aliases_resolve_against_sec(self):
        try:
            contact_str = contact.resolve()
        except UserStop as exc:
            raise unittest.SkipTest(str(exc))
        client = sec_http.Client(contact=contact_str)
        from pathlib import Path
        path = Path(__file__).resolve().parents[1] / "data" / "trust_aliases.json"
        aliases = json.loads(path.read_text(encoding="utf-8"))
        for alias, info in aliases.items():
            token = alias.split("-", 1)[1] if "-" in alias else alias
            name, cik = trusts.resolve(alias, client, aliases=aliases)
            self.assertEqual(cik, str(info["cik"]).lstrip("0"))
            self.assertIn(token, name)


if __name__ == "__main__":
    unittest.main()
