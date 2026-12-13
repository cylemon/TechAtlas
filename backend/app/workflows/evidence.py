from __future__ import annotations

import re

from app.normalization import normalize_text


def _char_bigrams(text: str) -> set[str]:
    compact = re.sub(r"\s+", "", text)
    if len(compact) < 2:
        return {compact} if compact else set()
    return {compact[index : index + 2] for index in range(len(compact) - 1)}


def evidence_quote_hits(evidence_quote: str, raw_excerpt: str) -> bool:
    """Hard admission gate: the quote must be a verbatim substring.

    Punctuation/quotes/whitespace differences are normalised; the quote may
    not be paraphrased or translated.
    """
    normalized_quote = normalize_text(evidence_quote)
    normalized_source = normalize_text(raw_excerpt)
    if not normalized_quote or not normalized_source:
        return False
    return normalized_quote in normalized_source


def calc_evidence_grounding(
    evidence_quote: str,
    raw_excerpt: str,
    is_direct_statement: bool = True,
) -> float:
    """Audit score for how well a quote is anchored in the source.

    A normalised verbatim hit scores 1.0. Partial overlap at >= 0.70 scores
    0.65. Everything else is treated as fabricated (0.20). Cross-sentence
    statements are capped at 0.75. Admission uses ``evidence_quote_hits``
    separately; this score is only stored for audit and display.
    """
    normalized_quote = normalize_text(evidence_quote)
    normalized_source = normalize_text(raw_excerpt)
    if not normalized_quote or not normalized_source:
        return 0.20

    if normalized_quote in normalized_source:
        score = 1.0
    else:
        has_cjk = any(
            "一" <= char <= "鿿" for char in normalized_quote
        )
        if has_cjk or " " not in normalized_quote:
            quote_units = _char_bigrams(normalized_quote)
            source_units = _char_bigrams(normalized_source)
        else:
            quote_units = set(normalized_quote.split())
            source_units = set(normalized_source.split())
        overlap = len(quote_units & source_units) / max(len(quote_units), 1)
        score = 0.65 if overlap >= 0.70 else 0.20

    if not is_direct_statement:
        score = min(score, 0.75)
    return round(score, 4)


def calc_ontology_alignment(
    is_custom: bool,
    custom_label: str | None,
    custom_definition: str | None,
) -> float:
    if not is_custom:
        return 1.0
    label_ok = bool(
        custom_label and 2 <= len(custom_label.strip()) <= 12
    )
    definition_ok = bool(
        custom_definition and len(custom_definition.strip()) >= 6
    )
    return 0.80 if (label_ok and definition_ok) else 0.55


def compute_calibrated_confidence(
    occurrence_count: int,
    total_runs: int,
    evidence_quote: str,
    raw_excerpt: str,
    is_custom: bool,
    custom_label: str | None = None,
    custom_definition: str | None = None,
    is_direct_statement: bool = True,
) -> dict:
    self_consistency = round(
        min(occurrence_count / max(total_runs, 1), 1.0), 4
    )
    evidence_grounding = calc_evidence_grounding(
        evidence_quote, raw_excerpt, is_direct_statement
    )
    ontology_alignment = calc_ontology_alignment(
        is_custom, custom_label, custom_definition
    )
    confidence = round(
        0.4 * self_consistency
        + 0.4 * evidence_grounding
        + 0.2 * ontology_alignment,
        4,
    )
    return {
        "confidence_score": confidence,
        "self_consistency": self_consistency,
        "evidence_grounding": evidence_grounding,
        "ontology_alignment": ontology_alignment,
    }
