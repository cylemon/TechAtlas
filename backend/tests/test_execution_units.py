from __future__ import annotations

from app.services.execution_units import (
    EXECUTION_UNIT_BY_DISPLAY_NAME,
    EXECUTION_UNIT_BY_KEY,
    EXECUTION_UNITS,
)


def test_execution_unit_catalog_is_complete_and_unique() -> None:
    keys = [unit.key for unit in EXECUTION_UNITS]
    names = [unit.display_name for unit in EXECUTION_UNITS]
    assert len(keys) == len(set(keys))
    assert len(names) == len(set(names))
    assert len(EXECUTION_UNITS) == 9
    assert set(EXECUTION_UNIT_BY_KEY) == set(keys)
    assert set(EXECUTION_UNIT_BY_DISPLAY_NAME) == set(names)
    assert not any(unit.display_name.endswith("Agent") for unit in EXECUTION_UNITS)
    assert not any(hasattr(unit, "name") for unit in EXECUTION_UNITS)


def test_only_atlas_is_a_runtime_agent() -> None:
    agents = [
        unit.key
        for unit in EXECUTION_UNITS
        if unit.unit_type == "AGENT"
    ]
    assert agents == ["atlas"]


def test_execution_unit_types_and_labels() -> None:
    by_type: dict[str, list[str]] = {}
    for unit in EXECUTION_UNITS:
        by_type.setdefault(unit.unit_type, []).append(unit.key)
        assert unit.display_name
        assert unit.work_unit
        assert unit.group_label
        assert unit.role
        assert unit.boundaries

    assert by_type["AGENT"] == ["atlas"]
    assert len(by_type["WORKFLOW"]) == 5
    assert sorted(by_type["MODEL_TASK"]) == [
        "domain_name_review",
        "domain_profile",
    ]
    assert by_type["MODEL_SERVICE"] == ["embedding"]
    assert (
        EXECUTION_UNIT_BY_KEY["embedding"].metrics_available
        is True
    )
    assert EXECUTION_UNIT_BY_KEY["atlas"].metrics_available is True
