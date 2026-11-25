# Evaluating /cre-credit

Thank you for reviewing `/cre-credit`, a reproducible commercial real estate credit analysis skill and Python 3.10+ standard-library-only toolchain.

## 5-minute offline verification

```bash
git clone <repo-url> cre-credit
cd cre-credit
python3 install.py --check
```

`install.py --check` installs the skill into a temporary directory, runs the unit test suite, executes offline smoke runs for `loan`, `property`, and `market` modes with zero network calls and no credentials, and prints `INSTALL SUMMARY`.

To try the skill interactively in your coding agent:

```bash
python3 install.py
```

Then run either:

- `/cre-credit loan CGCMT-2022-GC48 6 --offline`
- `/cre-credit property`

Outputs are written to `cre-credit/run/` (`data.csv`, `calcs.csv`, `handoff.md`) and archived under `cre-credit/runs/`.

## Honest claim

A reproducible commercial real estate credit prototype. For a public CMBS loan, code re-reads every SEC Form ABS-EE XML element and checks every AI-quoted 424B2 prospectus line; for a user-described property, inputs are user-stated and labelled as such; for Canadian multifamily properties and market exhibits, CMHC Rental Market Survey cells carry their reliability letters and cover 3+ unit rental apartments and row houses only. Code runs every calculation from one written policy file and writes all inputs and outputs to CSV. No machine learning. Not for credit approval; policy limits are desk choices, and the 85% US supervisory LTV ceiling reference (12 CFR Part 34, Subpart D, Appendix A) is unverified until R0-2 completes.

## Supported agents and test status

Live-tested agents: Claude Code with Claude Haiku (pending B10b live runs) and Claude Sonnet (pending B10b live runs); opencode with DeepSeek (pending B10a/B10b live runs). Codex is installed but not live-tested.

Platform CI status: Linux (`ubuntu-latest`, Python 3.10+) is tested in CI; macOS and Windows are not tested.
