from __future__ import annotations

from app.db.models import SystemConfig

SCOUT_CAP_KEY = "scout.max_candidates_per_item"


def _cap(response) -> int:
    return response.json()["data"]["scout"]["max_candidates_per_item"]


async def test_get_configs_returns_default(client):
    response = await client.get("/api/v1/configs")

    assert response.status_code == 200, response.text
    assert response.json() == {
        "code": 0,
        "message": "ok",
        "data": {
            "scout": {"max_candidates_per_item": 3},
            "source": {
                "zero_relevance_unbind_threshold": 20,
                "no_relevant_days": 90,
                "max_sources_per_domain": 15,
                "max_sources_per_category": 3,
                "cold_start_days": 45,
                "news_scan_include_patch": False,
                "max_new_sources_per_day": 10,
                "max_audits_per_day": 12,
                "audit_interval_hours": 24,
                "discovery_search_api_enabled": False,
            },
        },
    }


async def test_patch_configs_persists_value(client, app):
    response = await client.patch(
        "/api/v1/configs",
        json={"scout": {"max_candidates_per_item": 7}},
    )

    assert response.status_code == 200, response.text
    assert _cap(response) == 7
    assert _cap(await client.get("/api/v1/configs")) == 7

    async with app.state.session_factory() as session:
        config = await session.get(SystemConfig, SCOUT_CAP_KEY)
        assert config is not None
        assert config.config_value == "7"
        assert config.value_type == "INT"
        assert config.category == "CANDIDATE_POOL"


async def test_patch_configs_rejects_invalid_values(client):
    for value in (0, 11, 2.5):
        response = await client.patch(
            "/api/v1/configs",
            json={"scout": {"max_candidates_per_item": value}},
        )
        assert response.status_code == 422, (value, response.text)

    assert _cap(await client.get("/api/v1/configs")) == 3


async def test_patch_configs_rejects_hidden_quality_threshold(client):
    response = await client.patch(
        "/api/v1/configs",
        json={
            "source": {
                "zero_relevance_unbind_threshold": 20,
                "no_relevant_days": 90,
                "min_quality_score": 0.7,
                "max_sources_per_domain": 8,
                "max_new_sources_per_day": 10,
                "max_audits_per_day": 12,
                "audit_interval_hours": 24,
                "discovery_search_api_enabled": False,
            }
        },
    )

    assert response.status_code == 422


async def test_patch_configs_rejects_unknown_fields(client):
    response = await client.patch(
        "/api/v1/configs",
        json={
            "scout": {
                "max_candidates_per_item": 4,
                "df_promotion_threshold": 2,
            }
        },
    )

    assert response.status_code == 422


async def test_get_configs_falls_back_when_stored_value_is_invalid(client, app):
    async with app.state.session_factory() as session:
        config = await session.get(SystemConfig, SCOUT_CAP_KEY)
        assert config is not None
        config.config_value = "99"
        await session.commit()

    response = await client.get("/api/v1/configs")

    assert response.status_code == 200, response.text
    assert _cap(response) == 3


async def test_source_config_supports_coverage_fields(client):
    response = await client.patch(
        "/api/v1/configs",
        json={
            "source": {
                "zero_relevance_unbind_threshold": 20,
                "no_relevant_days": 90,
                "max_sources_per_domain": 12,
                "max_sources_per_category": 4,
                "cold_start_days": 30,
                "news_scan_include_patch": True,
                "max_new_sources_per_day": 10,
                "max_audits_per_day": 12,
                "audit_interval_hours": 24,
                "discovery_search_api_enabled": False,
            }
        },
    )
    assert response.status_code == 200, response.text
    source = response.json()["data"]["source"]
    assert source["max_sources_per_domain"] == 12
    assert source["max_sources_per_category"] == 4
    assert source["cold_start_days"] == 30
    assert source["news_scan_include_patch"] is True


async def test_source_config_new_fields_are_optional_on_patch(client):
    response = await client.patch(
        "/api/v1/configs",
        json={
            "source": {
                "zero_relevance_unbind_threshold": 20,
                "no_relevant_days": 90,
                "max_sources_per_domain": 15,
                "max_new_sources_per_day": 10,
                "max_audits_per_day": 12,
                "audit_interval_hours": 24,
                "discovery_search_api_enabled": False,
            }
        },
    )
    assert response.status_code == 200, response.text
    source = response.json()["data"]["source"]
    assert source["max_sources_per_category"] == 3
    assert source["cold_start_days"] == 45
    assert source["news_scan_include_patch"] is False


async def test_source_config_rejects_invalid_coverage_fields(client):
    response = await client.patch(
        "/api/v1/configs",
        json={
            "source": {
                "zero_relevance_unbind_threshold": 20,
                "no_relevant_days": 90,
                "max_sources_per_domain": 15,
                "max_sources_per_category": 0,
                "cold_start_days": 30,
                "news_scan_include_patch": False,
                "max_new_sources_per_day": 10,
                "max_audits_per_day": 12,
                "audit_interval_hours": 24,
                "discovery_search_api_enabled": False,
            }
        },
    )
    assert response.status_code == 422
