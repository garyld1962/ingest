# Test fixtures — real-world documents

The files in `corpus/` are **real documents downloaded from public US government
websites**, not synthesized for this repo. They exist so the DOCX and PDF
extractors are exercised against files produced by Microsoft Word and Adobe
tooling in the wild, with the quirks that implies: empty template cells,
multi-paragraph table cells, direct-formatted pseudo-headings, form fields, and
multi-page layouts.

## Licensing

All four are works of the United States federal government, which are not
subject to copyright protection in the United States under
[17 U.S.C. § 105](https://www.law.cornell.edu/uscode/text/17/105). They are
redistributed here unmodified.

## Provenance

Retrieved 2026-08-20.

| File | Bytes | SHA-256 (first 16) | Source |
|------|-------|--------------------|--------|
| `nist-bia-template.docx` | 28,783 | `3fe358f1cf866c3a` | NIST SP 800-34 Rev. 1 — Business Impact Analysis template — <https://csrc.nist.gov/files/pubs/sp/800/34/r1/upd1/final/docs/sp800-34-rev1_bia_template.docx> |
| `nist-cui-poam-template.docx` | 30,683 | `0aa3cbb67eb49f8e` | NIST SP 800-171 Rev. 2 — CUI Plan of Action template — <https://csrc.nist.gov/files/pubs/sp/800/171/r2/upd1/final/docs/cui-plan-of-action-template-final.docx> |
| `gsa-change-request-form.docx` | 37,781 | `e147ec8ac3a5616c` | GSA M3 Playbook — Requirements Change Request Form template — <https://ussm.gsa.gov/assets/files/M3-Playbook-Change-Request-Form-Template.docx> |
| `irs-form-w9.pdf` | 140,815 | `2d420cbb4123dcf1` | IRS Form W-9 (Rev. March 2024) — <https://www.irs.gov/pub/irs-pdf/fw9.pdf> |

Full checksums are asserted by `test_fixture_bytes_are_unmodified` in
`tests/real_documents.rs`. If a fixture is ever re-downloaded, that test fails
first and loudly — every other assertion in the suite is keyed to these exact
bytes.

## What each fixture covers

- **`gsa-change-request-form.docx`** — the only fixture with real Word `Heading1`
  styles. Covers style-ID → markdown heading conversion and dense form tables.
- **`nist-bia-template.docx`** — prose-heavy. Its visible headings ("1. Overview",
  "3.1 Determine Process and System Criticality") are *direct-formatted*, not
  Word heading styles, so nothing maps to markdown headings. This is the common
  real-world case that forces the chunker onto its paragraph fallback.
- **`nist-cui-poam-template.docx`** — a single landscape table, 26 rows, 208
  cells, all but the header row blank. Covers table-only documents and empty-row
  handling. Two of its header cells hold two paragraphs each.
- **`irs-form-w9.pdf`** — 6 pages, ~38k characters of extracted text, a mix of
  form fields and dense instructional prose.
