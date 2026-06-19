"""
Drift test: the ErrorCode enum in code must exactly match the catalogue in
docs/guardrails.md §4. If someone adds a code in one place but not the other, this fails —
keeping the docs honest as the single source of truth for the agent contract.
"""
from __future__ import annotations

import re
from pathlib import Path

from app.domain.errors import ErrorCode

GUARDRAILS = Path(__file__).resolve().parents[1] / "docs" / "guardrails.md"


def _codes_documented_in_guardrails() -> set[str]:
    """
    Extract codes from the §4 table. Each row starts a line with the code as the first cell:
        | `VALIDATION_ERROR` | 422 | no | ... |
    The anchor `^\\|` (multiline) ensures we only pick up first-column codes, not codes that
    happen to be mentioned in prose elsewhere in the doc.
    """
    text = GUARDRAILS.read_text(encoding="utf-8")
    return set(re.findall(r"^\|\s*`([A-Z_]+)`\s*\|", text, flags=re.MULTILINE))


def test_enum_and_doc_catalogue_match():
    enum_codes = {code.value for code in ErrorCode}
    doc_codes = _codes_documented_in_guardrails()

    missing_in_doc = enum_codes - doc_codes
    missing_in_enum = doc_codes - enum_codes

    assert not missing_in_doc, f"Codes in ErrorCode but undocumented in guardrails §4: {missing_in_doc}"
    assert not missing_in_enum, f"Codes documented in guardrails §4 but missing from ErrorCode: {missing_in_enum}"
