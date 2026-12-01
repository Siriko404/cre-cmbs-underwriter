# cre-credit

`/cre-credit` is a commercial real estate credit analysis skill and Python 3.10+ standard-library-only toolchain (zero third-party packages). Code fetches, validates, computes, and writes every input and derived figure to CSV (`data.csv`, `calcs.csv`) and renders an audited Markdown handoff (`handoff.md`).

## Quickstart

Install and verify offline on Linux:

```bash
python3 install.py --check
python3 install.py
```

### Run offline CMBS loan review (`loan --offline`)

```text
/cre-credit loan CGCMT-2022-GC48 6 --offline
```

Or run the CLI pipeline directly:

```bash
python3 tools/fetch.py loan CGCMT-2022-GC48 6 --offline
cp cre-credit/run/sources/rows/rows_L6.json cre-credit/run/rows.json
python3 tools/check.py
python3 tools/finish.py
```

### Run property interview (`property`)

```text
/cre-credit property
```

Or run scripted offline with a JSON answer file:

```bash
python3 tools/fetch.py property --answers cache/property/usd_office.json --offline
python3 tools/check.py
python3 tools/finish.py
```

### Other modes

- **Watch mode:** `/cre-credit watch CGCMT-2022-GC48 --loans L6,L7 --months 3 --offline`
- **Market exhibit:** `/cre-credit market "Synthetic City" --offline` (or `/cre-credit market Ottawa --workbook <local.xlsx>`)

## SEC EDGAR contact (online runs only)

Online SEC EDGAR runs require a non-placeholder contact header (`Name <email>`). Set `SEC_CONTACT` or save it once:

```bash
python3 install.py --contact "Your Real Name <you@domain.org>"
```

The contact value is stored with `0600` permissions in `~/.config/cre-credit/contact.txt` and is never printed or logged. Offline runs (`--offline`) require no network access and no SEC contact.

## Uninstall

```bash
python3 install.py --uninstall
```

Removes only installed `cre-credit` skill directories containing `SKILL.md`; leaves `.venv`, `~/.config/cre-credit/contact.txt`, and user `cre-credit/` folders untouched.

## Honest claim

A reproducible commercial real estate credit prototype. For a public CMBS loan, code re-reads every SEC Form ABS-EE XML element and checks every AI-quoted 424B2 prospectus line; for a user-described property, inputs are user-stated and labelled as such; for Canadian multifamily properties and market exhibits, CMHC Rental Market Survey cells carry their reliability letters and cover 3+ unit rental apartments and row houses only. Code runs every calculation from one written policy file and writes all inputs and outputs to CSV. No machine learning. Not for credit approval; policy limits are desk choices, and the 85% US supervisory LTV ceiling reference (12 CFR Part 34, Subpart D, Appendix A) is unverified until R0-2 completes.

## Example outputs

Real, citation-audited CMBS loan outputs from live SEC Form ABS-EE & 424B2 runs are included under `examples/`:

| Trust / Loan | Income Basis | Credit Handoff | Calculations CSV |
|---|---|---|---|
| **Wells Fargo CMBS 2026-5C — Loan 24** | Annual (current) | [handoff.md](examples/wfcmt-2026-5c-loan24/handoff.md) | [calcs.csv](examples/wfcmt-2026-5c-loan24/calcs.csv) |
| **UBS CMBS 2017-C3 — Loan 13** | Annualized (part-year) | [handoff.md](examples/ubs-2017-c3-loan13/handoff.md) | [calcs.csv](examples/ubs-2017-c3-loan13/calcs.csv) |
| **BBCMS 2025-5C38 — Loan 3** | Annual (current) | [handoff.md](examples/bbcms-2025-5c38-loan3/handoff.md) | [calcs.csv](examples/bbcms-2025-5c38-loan3/calcs.csv) |

## Supported agents and test status

Live-tested agents: Claude Code with Claude Haiku (pending B10b live runs) and Claude Sonnet (pending B10b live runs); opencode with DeepSeek (pending B10a/B10b live runs). Codex is installed but not live-tested.

Platform CI status: Linux (`ubuntu-latest`, Python 3.10+) is tested in CI; macOS and Windows are not tested.
