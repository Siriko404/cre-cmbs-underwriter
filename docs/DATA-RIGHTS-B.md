# Data Rights (Part B)

## 9. R0 Verification Steps (External Facts Recorded from L1)

### R0-1: CMHC Licence Terms (File 05 U2) and CMHC City/Workbook Index
| Field | To fill in R0 |
|---|---|
| CMHC licence page URL | https://www.cmhc-schl.gc.ca/about-us/terms-conditions/hmip-terms-conditions |
| Date fetched (UTC) | 2026-11-25T01:30:09Z |
| Verbatim reuse/redistribution clause | "You are permitted to redistribute the Information to other individuals or entities, provided that such individuals or entities agree to be bound by these terms and conditions." |
| Raw `.xlsx` in `cache/` status (`ALLOWED` / `FORBIDDEN`) | UNCONFIRMED |
| Covered CMHC cities & official workbook URL pattern (`data/cmhc_cities.json`) | R0-1 pending |

Raw .xlsx status: UNCONFIRMED (L1 redistribution status: UNCLEAR; synthetic fixture used until owner decision and R0-1 CMA list complete)

### R0-2: US Supervisory LTV Ceiling (12 CFR Part 34, Subpart D, Appendix A)
| Field | To fill in R0 |
|---|---|
| Primary eCFR / GPO CFR URL | https://www.govinfo.gov/content/pkg/CFR-2026-title12-vol1/xml/CFR-2026-title12-vol1-part34.xml |
| Date fetched (UTC) | 2026-11-25T01:28:04Z |
| Verbatim improved-property LTV ceiling quote | "Appendix A to Subpart D of Part 34—Interagency Guidelines for Real Estate Lending" / "Improved property 85" |
| Confirmed ceiling value (%) | 85 |

### R0-3: Form ABS-EE Effective Date (File 05 F8), SEC ABS XML Technical Specification Provenance, SEC Endpoints
| Field | To fill in R0 |
|---|---|
| SEC Form ABS-EE / 17 CFR 229.1111(h) & 229.1125 URL | https://www.sec.gov/rules-regulations/staff-guidance/corporation-finance-interpretations-cfis/asset-backed-securities |
| Date fetched (UTC) | 2026-11-25T01:28:17Z |
| Verbatim effective-date quote (23 Nov 2016) | "The asset-level data requirements are applicable only to securitizations in which the initial bona fide offer occurs on or after November 23, 2016." |
| SEC ABS XML Technical Specification URL, version, and ZIP SHA-256 | https://www.sec.gov/submit-filings/technical-specifications ; Version 3.1 (2023-09-18) ; https://www.sec.gov/files/absxml-31.zip ; SHA-256 0d5dcc22e9e9dba6454133cfacac5c8059b869262312da49af3213f8b159d995 |
| Verification status of `data/loan_fields.json` element names | 79 of 80 verified in eis_ABS_CMBSAssetData.xsd v3.1 (mostRecentOperatingExpensesAmount not in v3.1 XSD; operatingExpensesAmount verified) |
| SEC entity-search endpoint URL and depositor CIK rule | TBD |

### R0-4: Cross-OS Agent Skill Folder Paths
| Agent | OS (Linux / macOS / Windows) | Verified user skill path | Verified project skill path | Date checked |
|---|---|---|---|---|
| Claude Code | Linux, macOS, Windows (OS-neutral vendor docs) | `~/.claude/skills/` | `.claude/skills/` | 2026-11-25T01:41:38Z |
| opencode | Linux, macOS, Windows (OS-neutral vendor docs) | `~/.config/opencode/skills` | `.opencode/skills` | 2026-11-25T01:30:12Z |
| Codex | Linux, macOS, Windows (OS-neutral vendor docs) | `$HOME/.agents/skills` | `.agents/skills` | 2026-11-25T01:30:12Z |
