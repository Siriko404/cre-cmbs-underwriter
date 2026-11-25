"""Trust resolution by CIK, NAME=CIK, alias, and entity search."""

import io
import json
import unittest
from contextlib import redirect_stdout
from unittest import mock

from crecredit import trusts
from crecredit.errors import StepFailed, UserStop


class FakeClient:
    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    def get(self, url):
        self.calls.append(url)
        if url in self.responses:
            value = self.responses[url]
        else:
            for key, value in self.responses.items():
                if key in url or url in key:
                    break
            else:
                raise AssertionError("unexpected url: {0}".format(url))
        if isinstance(value, (dict, list)):
            return json.dumps(value).encode("utf-8")
        if isinstance(value, str):
            return value.encode("utf-8")
        return value


SUBMISSIONS = {"name": "SEC Test Trust 2022-GC48", "cik": "0001924870"}


class TrustsTests(unittest.TestCase):
    def test_cik_digits(self):
        url = "https://data.sec.gov/submissions/CIK0001924870.json"
        client = FakeClient({url: SUBMISSIONS})
        buf = io.StringIO()
        with redirect_stdout(buf):
            name, cik = trusts.resolve("1924870", client)
        self.assertEqual(name, "SEC Test Trust 2022-GC48")
        self.assertEqual(cik, "1924870")
        self.assertIn("trust: 1924870 = SEC Test Trust 2022-GC48, CIK 1924870", buf.getvalue())

    def test_name_eq_cik(self):
        client = FakeClient({})
        buf = io.StringIO()
        with redirect_stdout(buf):
            name, cik = trusts.resolve("My Trust=000123", client)
        self.assertEqual(name, "My Trust")
        self.assertEqual(cik, "123")
        self.assertEqual(client.calls, [])
        self.assertIn("trust: My Trust=000123 = My Trust, CIK 123", buf.getvalue())

    def test_alias_case_insensitive(self):
        aliases = {"CGCMT-2022-GC48": {"cik": "1924870"}}
        url = "https://data.sec.gov/submissions/CIK0001924870.json"
        client = FakeClient({url: SUBMISSIONS})
        buf = io.StringIO()
        with redirect_stdout(buf):
            name, cik = trusts.resolve("cgcmt-2022-gc48", client, aliases=aliases)
        self.assertEqual(name, "SEC Test Trust 2022-GC48")
        self.assertEqual(cik, "1924870")

    def test_alias_space_form(self):
        aliases = {"BBCMS-2022-C17": {"cik": "1937985"}}
        submissions = {"name": "SEC Test Trust 2022-C17", "cik": "0001937985"}
        url = "https://data.sec.gov/submissions/CIK0001937985.json"
        client = FakeClient({url: submissions})
        buf = io.StringIO()
        with redirect_stdout(buf):
            name, cik = trusts.resolve("BBCMS 2022-C17", client, aliases=aliases)
        self.assertEqual(name, "SEC Test Trust 2022-C17")
        self.assertEqual(cik, "1937985")

    def test_unlisted_alias_stops(self):
        aliases = {}
        # default endpoints has entity_search null
        with self.assertRaises(UserStop) as ctx:
            trusts.resolve("FOO", FakeClient({}), aliases=aliases)
        self.assertEqual(str(ctx.exception), "Give the trust's SEC name or CIK")

        # non-null entity_search still stops for no-space unlisted alias
        endpoints = {"entity_search": {
            "url": "https://example.test/search?q={q}",
            "names": "results",
            "name_key": "name",
            "cik_key": "cik",
        }}
        with mock.patch.object(trusts, "_load_endpoints", return_value=endpoints):
            with self.assertRaises(UserStop) as ctx2:
                trusts.resolve("FOO", FakeClient({}), aliases=aliases)
            self.assertEqual(str(ctx2.exception), "Give the trust's SEC name or CIK")

    def test_multiple_matches_message(self):
        endpoints = {"entity_search": {
            "url": "https://example.test/search?q={q}",
            "names": "results",
            "name_key": "name",
            "cik_key": "cik",
        }}
        response = {"results": [
            {"name": "Trust One", "cik": "000111"},
            {"name": "Trust Two", "cik": "000222"},
        ]}
        client = FakeClient({"https://example.test/search?q=Foo%20Trust": response})
        with mock.patch.object(trusts, "_load_endpoints", return_value=endpoints):
            with self.assertRaises(UserStop) as ctx:
                trusts.resolve("Foo Trust", client, aliases={})
        expected = (
            "Multiple SEC trusts match 'Foo Trust':\n"
            "Trust One (CIK 111)\n"
            "Trust Two (CIK 222)\n"
            "Rerun with the exact CIK or NAME=CIK."
        )
        self.assertEqual(str(ctx.exception), expected)

    def test_no_match_message(self):
        endpoints = {"entity_search": {
            "url": "https://example.test/search?q={q}",
            "names": "results",
            "name_key": "name",
            "cik_key": "cik",
        }}
        response = {"results": []}
        client = FakeClient({"https://example.test/search?q=Foo%20Trust": response})
        with mock.patch.object(trusts, "_load_endpoints", return_value=endpoints):
            with self.assertRaises(UserStop) as ctx:
                trusts.resolve("Foo Trust", client, aliases={})
        self.assertEqual(
            str(ctx.exception),
            "No SEC entity matched 'Foo Trust'. Provide the trust's SEC CIK or exact SEC name.",
        )

    def test_search_single_match_prints(self):
        endpoints = {"entity_search": {
            "url": "https://example.test/search?q={q}",
            "names": "results",
            "name_key": "name",
            "cik_key": "cik",
        }}
        response = {"results": [{"name": "Trust One", "cik": "000111"}]}
        client = FakeClient({"https://example.test/search?q=Foo%20Trust": response})
        buf = io.StringIO()
        with mock.patch.object(trusts, "_load_endpoints", return_value=endpoints):
            with redirect_stdout(buf):
                name, cik = trusts.resolve("Foo Trust", client, aliases={})
        self.assertEqual((name, cik), ("Trust One", "111"))
        self.assertIn("trust: Foo Trust = Trust One, CIK 111", buf.getvalue())


    def test_depositor_cik_found(self):
        page = "<html><DEPOSITOR-CIK>0001258361</DEPOSITOR-CIK></html>"
        client = FakeClient({"https://www.sec.gov/Archives/edgar/data/1924870/000188852426019083/0001888524-26-019083-index-headers.html": page})
        self.assertEqual(
            trusts.depositor_cik(client, "1924870", "0001888524-26-019083"),
            "1258361",
        )

    def test_depositor_cik_missing(self):
        page = "<html><OTHER>value</OTHER></html>"
        client = FakeClient({"https://www.sec.gov/Archives/edgar/data/1924870/000188852426019083/0001888524-26-019083-index-headers.html": page})
        self.assertIsNone(trusts.depositor_cik(client, "1924870", "0001888524-26-019083"))

    def test_depositor_cik_client_error_propagates(self):
        class ErrorClient:
            def get(self, url):
                raise StepFailed("fetch", "HTTP 500 from sec.gov")

        with self.assertRaises(StepFailed):
            trusts.depositor_cik(ErrorClient(), "1924870", "0001888524-26-019083")


if __name__ == "__main__":
    unittest.main()
