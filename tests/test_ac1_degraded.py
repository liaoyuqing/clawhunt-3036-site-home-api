"""AC1：活动 mock 抛异常时接口返回 200，且 data.degraded 包含 featured_events。"""

from __future__ import annotations

import pytest

from app.services.activity import ActivityUnavailable


def test_activity_failure_keeps_200(client, provider):
    provider.raise_error = True
    response = client.get("/api/site/home")

    assert response.status_code == 200
    body = response.json()
    assert "featured_events" in body["data"]["degraded"]
    assert body["data"]["degraded"] == ["featured_events"]
    # meta.degraded 为同值兼容镜像，两者必须一致。
    assert body["meta"]["degraded"] == body["data"]["degraded"]


def test_degraded_section_value_is_null_not_empty(client, provider):
    provider.raise_error = True
    body = client.get("/api/site/home").json()

    section = next(item for item in body["data"]["sections"] if item["key"] == "featured_events")
    assert section["value"] is None


def test_other_sections_survive_activity_failure(client, provider):
    healthy = client.get("/api/site/home").json()

    provider.raise_error = True
    degraded = client.get("/api/site/home").json()

    def payload(body):
        return {
            item["key"]: item["value"]
            for item in body["data"]["sections"]
            if item["key"] != "featured_events"
        }

    assert payload(degraded) == payload(healthy)
    assert len(degraded["data"]["sections"]) == len(healthy["data"]["sections"])


def test_two_downstreams_keep_sort_order(client, provider):
    provider.raise_error = True
    container = client.app.state.container
    from app.services import home_service

    with container.session_factory() as session:
        payload = home_service.assemble(
            session,
            org_id="org-demo-hub",
            site_id="site-demo-hub",
            activity_provider=provider,
        )

    stats_section = next(item for item in payload.sections if item.key == "highlight_stats")
    stats_section.value = None
    stats_section.degraded = True

    assert payload.degraded == ["featured_events", "highlight_stats"]
    orders = [item.sort_order for item in payload.sections]
    assert orders == sorted(orders)


def test_degraded_is_empty_list_when_all_healthy(client):
    body = client.get("/api/site/home").json()

    assert body["data"]["degraded"] == []
    assert body["meta"]["degraded"] == []
    assert all(item["value"] is not None for item in body["data"]["sections"])


def test_no_five_hundred_and_no_empty_object(client, provider):
    provider.raise_error = True
    response = client.get("/api/site/home")

    assert response.status_code == 200
    body = response.json()
    section = next(item for item in body["data"]["sections"] if item["key"] == "featured_events")
    assert section["value"] is None
    assert section["value"] != {}
