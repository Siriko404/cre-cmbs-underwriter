"""FETCH step: offline cache, four modes, manifest, passages and arg validation."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import unittest
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from crecredit import contact, failclosed, fetch_steps, paths, prospectus
from tests.helpers import temp_workdir

REPO = Path(__file__).resolve().parents[1]
CACHE_MINI = REPO / "tests" / "fixtures" / "cache_mini"
PROPERTY_FIXTURES = REPO / "tests" / "fixtures" / "property"
NOW = datetime(2026, 11, 20, 12, 0, 0, tzinfo=timezone.utc)

TRUST_CIK = "9999999"
TRUST_NAME = "Invented Trust 2022-XX1"
ACC3 = "0009999999-26-000003"
ACC2 = "0009999999-26-000002"
ACC1 = "0009999999-26-000001"
ACC4 = "0009999999-26-000004"
DEPOSITOR = "8888888"
DEP_OTHER = "0008888888-26-000001"
DEP_SERIES = "0008888888-26-000002"

MINI_XML = (
    '<?xml version="1.0" encoding="utf-8"?>\n<assets>'
    '<assetNumber>6</assetNumber>'
    '<reportPeriodEndScheduledLoanBalanceAmount>1000000</reportPeriodEndScheduledLoanBalanceAmount>'
    '</assets>\n'
).encode("utf-8")


@contextmanager
def mini_cache():
    key = "CRE_CREDIT_CACHE"
    previous = os.environ.get(key)
    os.environ[key] = str(CACHE_MINI)
    try:
        yield CACHE_MINI
    finally:
        if previous is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = previous


class FakeClient:
    """URL -> response; a trailing '*' marks a prefix match."""

    def __init__(self, responses):
        self.responses = dict(responses)
        self.calls = []

    def get(self, url):
        self.calls.append(url)
        for key, value in self.responses.items():
            if key == url or (key.endswith("*") and url.startswith(key[:-1])):
                if isinstance(value, (dict, list)):
                    return json.dumps(value).encode("utf-8")
                if isinstance(value, str):
                    return value.encode("utf-8")
                return value
        raise AssertionError("unexpected url: {0}".format(url))


def submissions_url(cik):
    return "https://data.sec.gov/submissions/CIK{0}.json".format(str(cik).zfill(10))


def edgar_base(cik, accession):
    return "https://www.sec.gov/Archives/edgar/data/{0}/{1}".format(
        int(cik), accession.replace("-", "")
    )


def index_url(cik, accession):
    return "{0}/index.json".format(edgar_base(cik, accession))


def headers_url(cik, accession):
    return "{0}/{1}-index-headers.html".format(edgar_base(cik, accession), accession)


def doc_url(cik, accession, name):
    return "{0}/{1}".format(edgar_base(cik, accession), name)


def submissions(entries, name=TRUST_NAME, cik=TRUST_CIK):
    return {
        "name": name,
        "cik": str(cik).zfill(10),
        "filings": {"recent": {
            "accessionNumber": [entry[0] for entry in entries],
            "form": [entry[1] for entry in entries],
            "filingDate": [entry[2] for entry in entries],
        }},
    }


def index_payload(accession, names, title=None):
    directory = {
        "name": accession,
        "item": [{"name": name, "size": 1, "type": "document"} for name in names],
    }
    if title is not None:
        directory["title"] = title
    return {"directory": directory}


def online_responses(entries, header="<html></html>"):
    responses = {submissions_url(TRUST_CIK): submissions(entries)}
    for accession, form, _ in entries:
        if form == "ABS-EE":
            responses[index_url(TRUST_CIK, accession)] = index_payload(
                accession, ["ex102.xml"]
            )
            responses[doc_url(TRUST_CIK, accession, "ex102.xml")] = MINI_XML
            responses[headers_url(TRUST_CIK, accession)] = header
    return responses


def run_ok(argv, client=None):
    with redirect_stdout(io.StringIO()):
        return fetch_steps.run(argv, client=client, now=NOW)


def invoke(argv, client=None):
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = failclosed.main_wrapper(
            "fetch",
            lambda: fetch_steps.run(argv, client=client, now=NOW),
            paths.run_dir(),
        )
    return code, out.getvalue() + err.getvalue()


def request():
    return json.loads((paths.run_dir() / "request.json").read_text(encoding="utf-8"))


def manifest():
    return json.loads(
        (paths.run_dir() / "sources" / "manifest.json").read_text(encoding="utf-8")
    )


def passages():
    return (paths.run_dir() / "passages.md").read_text(encoding="utf-8")


def assert_own_loan(text, asset):
    """FETCH-01 control: only the requested loan may appear in passages."""
    headings = re.findall(r"LOAN #(\d+)\b", text)
    rows = re.findall(r"(?m)^\d+: (\d+) \|", text)
    foreign = [number for number in headings + rows if number != str(asset)]
    if foreign:
        raise AssertionError(
            "passages contain a loan other than {0}: {1}".format(asset, foreign)
        )
    return True


def write_answers(path, **overrides):
    data = json.loads(
        (CACHE_MINI / "properties" / "mini_answers.json").read_text(encoding="utf-8")
    )
    data.update(overrides)
    Path(path).write_text(json.dumps(data), encoding="utf-8")
    return str(path)


class LoanOfflineTests(unittest.TestCase):
    def test_loan_offline_writes_sources_and_passages(self):
        with temp_workdir() as tmp, mini_cache():
            run_ok(["loan", TRUST_CIK, "6", "--offline"])
            directory = paths.run_dir()
            req = request()
            expected_keys = {
                "mode", "trust_input", "trust_name", "cik", "asset", "loans",
                "months", "as_of", "offline", "city", "workbook", "answers",
            }
            self.assertEqual(set(req), expected_keys)
            self.assertEqual(req["mode"], "loan")
            self.assertEqual(req["trust_input"], TRUST_CIK)
            self.assertEqual(req["trust_name"], TRUST_NAME)
            self.assertEqual(req["cik"], TRUST_CIK)
            self.assertEqual(req["asset"], "6")
            self.assertEqual(req["as_of"], "2026-11-01")
            self.assertTrue(req["offline"])

            sources = directory / "sources"
            for accession in (ACC3, ACC2, ACC1):
                self.assertTrue((sources / "abs" / (accession + ".xml")).is_file())
            self.assertTrue((sources / "prospectus" / "prospectus.html").is_file())
            lines = (sources / "prospectus" / "lines.txt").read_text(encoding="utf-8")
            self.assertIn("6 | Office | 1,000,000", lines)

            text = passages()
            self.assertIn("## P1 (file: sources/prospectus/lines.txt, lines 4-5)", text)
            self.assertIn("## P2 (file: sources/prospectus/lines.txt, lines 11-14)", text)
            self.assertIn("LOAN #6 Summary", text)
            self.assertTrue(assert_own_loan(text, "6"))

            man = manifest()
            self.assertEqual(man["fetched_utc"], "2026-11-20T12:00:00Z")
            self.assertEqual(man["prospectus"], "run/sources/prospectus/prospectus.html")
            self.assertEqual(man["prospectus_filing_date"], "2026-10-20")
            self.assertEqual(man["duplicates"], [])
            self.assertEqual(man["fallbacks"], [])
            paths_seen = [entry["path"] for entry in man["files"]]
            self.assertIn("run/sources/abs/" + ACC3 + ".xml", paths_seen)
            for entry in man["files"]:
                target = Path(tmp) / entry["path"]
                self.assertEqual(
                    entry["sha256"], hashlib.sha256(target.read_bytes()).hexdigest()
                )

            cached_rows = json.loads(
                (sources / "rows" / "rows_L6.json").read_text(encoding="utf-8")
            )
            source_rows = json.loads(
                (CACHE_MINI / "trusts" / TRUST_CIK / "rows_L6.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(cached_rows, source_rows)
            self.assertFalse((directory / "rows.json").exists())

    def test_asset_l_prefix(self):
        outputs = []
        for raw in ("L6", "l6", "6"):
            with temp_workdir(), mini_cache():
                run_ok(["loan", TRUST_CIK, raw, "--offline"])
                outputs.append((request()["asset"], passages()))
        self.assertEqual([asset for asset, _ in outputs], ["6", "6", "6"])
        self.assertEqual(outputs[0][1], outputs[1][1])
        self.assertEqual(outputs[1][1], outputs[2][1])
        for _, text in outputs:
            self.assertTrue(assert_own_loan(text, "6"))

    def test_asset_not_found_message(self):
        with temp_workdir(), mini_cache():
            code, out = invoke(["loan", TRUST_CIK, "7", "--offline"])
            self.assertEqual(code, 2)
            self.assertTrue(
                out.endswith(
                    "Asset '7' not found in latest ABS-EE filing "
                    "({0}, 2026-10-13). Available assets: 6.\n".format(ACC3)
                ),
                out,
            )
            self.assertIn("trust: {0} = {1}, CIK {0}".format(TRUST_CIK, TRUST_NAME), out)

    def test_uncached_offline_message(self):
        with temp_workdir(), mini_cache():
            code, out = invoke(["loan", "1234567", "6", "--offline"])
            self.assertEqual(code, 2)
            self.assertEqual(
                out,
                "Offline cache does not contain '1234567'. Cached cases: 9999999.\n",
            )
        with temp_workdir(), mini_cache():
            code, out = invoke(["market", "Atlantis", "--offline"])
            self.assertEqual(code, 2)
            self.assertEqual(
                out,
                "Offline cache does not contain 'Atlantis'. "
                "Cached cases: Synthetic City.\n",
            )

    def test_as_of_after_cache_date(self):
        with temp_workdir(), mini_cache():
            code, out = invoke(
                ["loan", TRUST_CIK, "6", "--offline", "--as-of", "2026-12-01"]
            )
            self.assertEqual(code, 2)
            self.assertEqual(
                out,
                "--as-of 2026-12-01 is later than offline cache date 2026-11-01.\n",
            )

    def test_invalid_months_and_loans(self):
        cases = [
            ["watch", TRUST_CIK, "--loans", "6", "--months", "0", "--offline"],
            ["watch", TRUST_CIK, "--loans", "6", "--months", "13", "--offline"],
            ["watch", TRUST_CIK, "--loans", "", "--offline"],
            ["watch", TRUST_CIK, "--loans", ",".join(str(n) for n in range(51)), "--offline"],
        ]
        for argv in cases:
            with self.subTest(argv=argv), temp_workdir(), mini_cache():
                code, out = invoke(argv)
                self.assertEqual(code, 2)
                self.assertTrue(out.strip())

    def test_duplicates_in_manifest(self):
        entries = [
            (ACC4, "ABS-EE", "2026-10-13"),
            (ACC3, "ABS-EE", "2026-10-13"),
            (ACC2, "ABS-EE", "2026-09-13"),
        ]
        with temp_workdir():
            run_ok(
                ["loan", TRUST_CIK, "6", "--as-of", "2026-10-31"],
                client=FakeClient(online_responses(entries)),
            )
            man = manifest()
            self.assertEqual(man["duplicates"], [{
                "accession": ACC3,
                "duplicate_of": ACC4,
                "filing_date": "2026-10-13",
            }])
            self.assertIn("duplicate_accession", man["fallbacks"])
            self.assertFalse((paths.run_dir() / "sources" / "abs" / (ACC3 + ".xml")).exists())

    def test_no_prospectus_case(self):
        entries = [(ACC3, "ABS-EE", "2026-10-13")]
        with temp_workdir():
            run_ok(
                ["loan", TRUST_CIK, "6"],
                client=FakeClient(online_responses(entries)),
            )
            man = manifest()
            self.assertIsNone(man["prospectus"])
            self.assertIsNone(man["prospectus_filing_date"])
            self.assertIn("no_prospectus", man["fallbacks"])
            self.assertEqual(passages(), "no prospectus found\n")
            self.assertFalse((paths.run_dir() / "sources" / "prospectus").exists())

    def test_depositor_prospectus(self):
        entries = [(ACC3, "ABS-EE", "2026-10-13")]
        responses = online_responses(
            entries, header="<html><DEPOSITOR-CIK>0008888888</DEPOSITOR-CIK></html>"
        )
        responses[submissions_url(DEPOSITOR)] = submissions(
            [
                (DEP_OTHER, "424B2", "2026-10-25"),
                (DEP_SERIES, "424B2", "2026-10-21"),
            ],
            name="Depositor 424B2 Trust",
            cik=DEPOSITOR,
        )
        responses[index_url(DEPOSITOR, DEP_OTHER)] = index_payload(
            DEP_OTHER, ["other-prospectus.htm"]
        )
        responses[index_url(DEPOSITOR, DEP_SERIES)] = index_payload(
            DEP_SERIES, ["series-2022-XX1-424b2.htm"]
        )
        responses[doc_url(DEPOSITOR, DEP_SERIES, "series-2022-XX1-424b2.htm")] = (
            "<html><p>SERIES PROSPECTUS</p></html>"
        )
        with temp_workdir():
            run_ok(
                ["loan", TRUST_CIK, "6", "--as-of", "2026-10-31"],
                client=FakeClient(responses),
            )
            man = manifest()
            self.assertEqual(
                man["prospectus"], "run/sources/prospectus/prospectus.html"
            )
            self.assertEqual(man["prospectus_filing_date"], "2026-10-21")
            html = paths.run_dir() / "sources" / "prospectus" / "prospectus.html"
            self.assertIn(b"SERIES PROSPECTUS", html.read_bytes())
            self.assertIn(
                "SERIES PROSPECTUS",
                (paths.run_dir() / "sources" / "prospectus" / "lines.txt").read_text(
                    encoding="utf-8"
                ),
            )

    def test_wrong_loan_passage_control(self):
        text = prospectus.flatten(
            (CACHE_MINI / "trusts" / TRUST_CIK / "mini_424b2.html").read_bytes()
        )
        own = prospectus.cut(text, "6")
        self.assertTrue(assert_own_loan(own, "6"))
        injected = own + prospectus.cut(text, "7")
        with self.assertRaises(AssertionError):
            assert_own_loan(injected, "6")


class OnlineContractTests(unittest.TestCase):
    def test_online_loan_request_has_resolved_trust(self):
        entries = [(ACC3, "ABS-EE", "2026-10-13")]
        with temp_workdir():
            run_ok(
                ["loan", TRUST_CIK, "6"],
                client=FakeClient(online_responses(entries)),
            )
            req = request()
            self.assertEqual(req["trust_name"], TRUST_NAME)
            self.assertEqual(req["cik"], TRUST_CIK)
            self.assertFalse(req["offline"])

    def test_online_watch_request_has_resolved_trust(self):
        entries = [(ACC3, "ABS-EE", "2026-10-13")]
        with temp_workdir():
            run_ok(
                ["watch", TRUST_CIK, "--loans", "6"],
                client=FakeClient(online_responses(entries)),
            )
            req = request()
            self.assertEqual(req["trust_name"], TRUST_NAME)
            self.assertEqual(req["cik"], TRUST_CIK)

    def test_online_watch_copies_cached_rows_and_still_uses_network(self):
        entries = [(ACC3, "ABS-EE", "2026-10-13")]
        client = FakeClient(online_responses(entries))
        with temp_workdir(), mini_cache():
            run_ok(["watch", TRUST_CIK, "--loans", "6"], client=client)
            self.assertIn(index_url(TRUST_CIK, ACC3), client.calls)
            self.assertIn(doc_url(TRUST_CIK, ACC3, "ex102.xml"), client.calls)
            files = [entry["path"] for entry in manifest()["files"]]
            self.assertIn("run/sources/abs/" + ACC3 + ".xml", files)
            self.assertIn("run/sources/rows/rows_L6.json", files)
            self.assertTrue(
                (paths.run_dir() / "sources" / "rows" / "rows_L6.json").is_file()
            )


class IndexReadTests(unittest.TestCase):
    def test_index_url_is_folder_index_json(self):
        self.assertEqual(
            fetch_steps._index_url("1937985", "0001888524-26-019883"),
            "https://www.sec.gov/Archives/edgar/data/1937985/"
            "000188852426019883/index.json",
        )

    def test_html_index_reply_fails_with_url(self):
        entries = [(ACC3, "ABS-EE", "2026-10-13")]
        responses = online_responses(entries)
        url = index_url(TRUST_CIK, ACC3)
        responses[url] = b"<!DOCTYPE HTML PUBLIC \"-//W3C//DTD HTML 4.01//EN\">"
        reason = "SEC returned non-JSON for " + url
        with temp_workdir():
            code, out = invoke(
                ["loan", TRUST_CIK, "6"], client=FakeClient(responses)
            )
            self.assertEqual(code, 1)
            self.assertIn("FAILED: " + reason, out)
            failed = (paths.run_dir() / "FAILED.md").read_text(encoding="utf-8")
            self.assertIn("- reason: " + reason, failed)


class WatchTests(unittest.TestCase):
    def test_watch_copies_cached_rows_and_fetches_months(self):
        with temp_workdir(), mini_cache():
            run_ok(
                ["watch", TRUST_CIK, "--loans", "L6,6", "--months", "2", "--offline"]
            )
            req = request()
            self.assertEqual(req["mode"], "watch")
            self.assertEqual(req["loans"], ["6"])
            self.assertEqual(req["months"], 2)
            self.assertEqual(req["asset"], None)
            self.assertFalse((paths.run_dir() / "passages.md").exists())
            self.assertIsNone(manifest()["prospectus_filing_date"])
            files = [entry["path"] for entry in manifest()["files"]]
            self.assertIn("run/sources/abs/" + ACC3 + ".xml", files)
            self.assertIn("run/sources/abs/" + ACC2 + ".xml", files)
            self.assertNotIn("run/sources/abs/" + ACC1 + ".xml", files)
            self.assertTrue(
                (paths.run_dir() / "sources" / "rows" / "rows_L6.json").is_file()
            )


class PropertyTests(unittest.TestCase):
    def test_property_answers_copied(self):
        answers = str(PROPERTY_FIXTURES / "base_ok.json")
        with temp_workdir(), mini_cache():
            run_ok(["property", "--answers", answers, "--offline"])
            original = json.loads(Path(answers).read_text(encoding="utf-8"))
            copied = json.loads(
                (paths.run_dir() / "rows.json").read_text(encoding="utf-8")
            )
            self.assertEqual(copied, original)
            self.assertEqual(request()["answers"], answers)
            self.assertEqual(request()["mode"], "property")
            self.assertFalse((paths.run_dir() / "sources" / "cmhc").exists())

    def test_interactive_rows_survive_fetch(self):
        with temp_workdir(), mini_cache():
            run_dir = paths.run_dir()
            run_dir.mkdir(parents=True)
            payload = json.dumps({"mode": "property", "confirmed": False, "answers": {}})
            (run_dir / "rows.json").write_text(payload, encoding="utf-8")
            (run_dir / "x").write_text("stale", encoding="utf-8")
            run_ok(["property", "--offline"])
            self.assertEqual(
                (run_dir / "rows.json").read_text(encoding="utf-8"), payload
            )
            self.assertFalse((run_dir / "x").exists())
            self.assertIsNone(request()["answers"])

        with temp_workdir(), mini_cache():
            code, out = invoke(["property", "--offline"])
            self.assertEqual(code, 2)
            self.assertEqual(
                out,
                "No interview answers found: run the property interview first "
                "(rows.json missing).\n",
            )

        with temp_workdir(), mini_cache():
            run_dir = paths.run_dir()
            run_dir.mkdir(parents=True)
            (run_dir / "rows.json").write_text("{bad json", encoding="utf-8")
            code, _ = invoke(["property", "--offline"])
            self.assertEqual(code, 1)
            self.assertIn("- step: fetch\n", (run_dir / "FAILED.md").read_text())

    def test_property_cmhc_only_for_canadian_multifamily(self):
        answers = str(CACHE_MINI / "properties" / "mini_answers.json")
        with temp_workdir() as tmp, mini_cache():
            run_ok(["property", "--answers", answers, "--offline"])
            files = [entry["path"] for entry in manifest()["files"]]
            self.assertEqual(len(files), 1)
            self.assertTrue(files[0].startswith("run/sources/cmhc/"))
            self.assertTrue((Path(tmp) / files[0]).is_file())

        with temp_workdir() as tmp:
            office = write_answers(Path(tmp) / "office.json", property_type="office")
            with mini_cache():
                run_ok(["property", "--answers", office, "--offline"])
            self.assertEqual(manifest()["files"], [])
            self.assertFalse((paths.run_dir() / "sources" / "cmhc").exists())

        with temp_workdir() as tmp:
            us = write_answers(Path(tmp) / "us.json", country="US", currency="USD")
            with mini_cache():
                run_ok(["property", "--answers", us, "--offline"])
            self.assertEqual(manifest()["files"], [])

    def test_property_online_needs_no_sec_contact(self):
        with temp_workdir() as tmp:
            answers = write_answers(
                Path(tmp) / "office.json", property_type="office",
                country="US", currency="USD",
            )
            with mock.patch.object(
                contact, "resolve", side_effect=AssertionError("contact resolved")
            ):
                run_ok(["property", "--answers", answers])
            self.assertTrue((paths.run_dir() / "rows.json").is_file())

    def test_property_workbook_flag(self):
        with temp_workdir() as tmp:
            answers = write_answers(Path(tmp) / "multi.json")
            with mini_cache():
                run_ok([
                    "property", "--answers", answers,
                    "--workbook", "tests/fixtures/synthetic/cmhc_sample.xlsx",
                    "--offline",
                ])
            files = [entry["path"] for entry in manifest()["files"]]
            self.assertEqual(len(files), 1)
            self.assertTrue(files[0].startswith("run/sources/cmhc/"))
            self.assertTrue((Path(tmp) / files[0]).is_file())

        with temp_workdir() as tmp:
            answers = write_answers(
                Path(tmp) / "office.json", property_type="office"
            )
            with mini_cache():
                run_ok([
                    "property", "--answers", answers,
                    "--workbook", "tests/fixtures/synthetic/cmhc_sample.xlsx",
                    "--offline",
                ])
            self.assertEqual(manifest()["files"], [])
            self.assertFalse((paths.run_dir() / "sources" / "cmhc").exists())


class MarketTests(unittest.TestCase):
    def test_market_offline_copies_workbook(self):
        with temp_workdir() as tmp, mini_cache():
            run_ok(["market", "Synthetic City", "--offline"])
            req = request()
            self.assertEqual(req["mode"], "market")
            self.assertEqual(req["city"], "Synthetic City")
            files = [entry["path"] for entry in manifest()["files"]]
            self.assertEqual(len(files), 1)
            self.assertTrue(files[0].startswith("run/sources/cmhc/"))
            self.assertTrue((Path(tmp) / files[0]).is_file())
            self.assertIsNone(manifest()["prospectus"])
            self.assertIsNone(manifest()["prospectus_filing_date"])


class FailureTests(unittest.TestCase):
    def test_run_cleared(self):
        with temp_workdir(), mini_cache():
            run_dir = paths.run_dir()
            run_dir.mkdir(parents=True)
            (run_dir / "x").write_text("stale", encoding="utf-8")
            (run_dir / "sources").mkdir()
            (run_dir / "sources" / "y").write_text("stale", encoding="utf-8")
            run_ok(["loan", TRUST_CIK, "6", "--offline"])
            self.assertFalse((run_dir / "x").exists())
            self.assertFalse((run_dir / "sources" / "y").exists())

    def test_cache_sha_mismatch_exit1(self):
        with temp_workdir() as tmp:
            cache = Path(tmp) / "cache"
            shutil.copytree(CACHE_MINI, cache)
            for path in (cache, *cache.rglob("*")):
                path.chmod(path.stat().st_mode | 0o200)
            target = cache / "trusts" / TRUST_CIK / (ACC3 + ".xml")
            target.write_bytes(target.read_bytes() + b"tamper")
            key = "CRE_CREDIT_CACHE"
            previous = os.environ.get(key)
            os.environ[key] = str(cache)
            try:
                code, out = invoke(["loan", TRUST_CIK, "6", "--offline"])
            finally:
                if previous is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = previous
            self.assertEqual(code, 1)
            self.assertIn(
                "FAILED: cache file corrupted: trusts/9999999/" + ACC3 + ".xml",
                out,
            )
            failed = (paths.run_dir() / "FAILED.md").read_text(encoding="utf-8")
            self.assertIn("- reason: cache file corrupted: ", failed)


if __name__ == "__main__":
    unittest.main()
