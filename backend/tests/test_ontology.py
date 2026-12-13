from __future__ import annotations

from app.ontology import (
    BRIDGE_RELATION_TYPES,
    EXTRACTION_RELATION_TYPES,
    relation_catalog,
    relation_selection_rules,
    validate_relation_types,
)


def test_relation_catalog_exposes_labels_and_direction() -> None:
    catalog = relation_catalog(EXTRACTION_RELATION_TYPES)
    assert "IS_A（是一种）" in catalog
    assert "PART_OF（包含于）" in catalog
    assert "USES（采用）" in catalog
    assert "CUSTOM_RELATION（自定义关系）" in catalog
    assert "IN_DOMAIN" not in catalog


def test_bridge_catalog_includes_domain_membership() -> None:
    catalog = relation_catalog(BRIDGE_RELATION_TYPES)
    assert "IN_DOMAIN（所属领域）" in catalog
    assert "CUSTOM_RELATION" not in catalog


def test_root_membership_rule_is_explicit() -> None:
    rules = relation_selection_rules(
        include_in_domain=True, include_custom_relation=False
    )
    assert "IN_DOMAIN" in rules
    assert "领域根节点" in rules
    assert "不要强行连接" in rules


def test_applies_to_rejects_tool_or_benchmark_target() -> None:
    assert (
        validate_relation_types(
            "APPLIES_TO", "TECHNIQUE", "BENCHMARK"
        )
        == "RELATION_TARGET_TYPE_MISMATCH"
    )
    assert (
        validate_relation_types(
            "APPLIES_TO", "CONCEPT", "TOOL"
        )
        == "RELATION_TARGET_TYPE_MISMATCH"
    )
    assert (
        validate_relation_types(
            "APPLIES_TO", "TECHNIQUE", "APPLICATION"
        )
        is None
    )
    assert (
        validate_relation_types(
            "APPLIES_TO", "CONCEPT", "CONCEPT"
        )
        is None
    )


def test_evaluated_on_requires_benchmark_target() -> None:
    assert (
        validate_relation_types(
            "EVALUATED_ON", "TECHNIQUE", "CONCEPT"
        )
        == "RELATION_TARGET_TYPE_MISMATCH"
    )
    assert (
        validate_relation_types(
            "EVALUATED_ON", "TECHNIQUE", "BENCHMARK"
        )
        is None
    )


def test_uses_cannot_target_application() -> None:
    assert (
        validate_relation_types(
            "USES", "TOOL", "APPLICATION"
        )
        == "RELATION_TARGET_TYPE_MISMATCH"
    )
    assert (
        validate_relation_types(
            "USES", "TOOL", "TECHNIQUE"
        )
        is None
    )


def test_is_a_accepts_concrete_to_abstract() -> None:
    assert (
        validate_relation_types(
            "IS_A", "TOOL", "CONCEPT"
        )
        is None
    )


def test_in_domain_requires_root_target() -> None:
    assert (
        validate_relation_types(
            "IN_DOMAIN", "TOOL", "CONCEPT", target_is_root=False
        )
        == "IN_DOMAIN_TARGET_NOT_ROOT"
    )
    assert (
        validate_relation_types(
            "IN_DOMAIN", "TOOL", "CONCEPT", target_is_root=True
        )
        is None
    )


def test_custom_relation_bypasses_type_ranges() -> None:
    assert (
        validate_relation_types(
            "CUSTOM_RELATION", "TOOL", "APPLICATION"
        )
        is None
    )
    assert (
        validate_relation_types("UNKNOWN", "TOOL", "APPLICATION")
        == "UNKNOWN_RELATION_TYPE"
    )
