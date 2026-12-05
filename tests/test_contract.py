"""契约测试：区块顺序、活动字段白名单、统计取值、缓存头与限流。"""

from __future__ import annotations

from datetime import datetime, timezone

from app.seed import ORG_ID, SITE_ID
from app.services.activity import EventCard


def test_sections_sorted_by_sort_order(client):
    body = client.get("/api/site/home").json()
    orders = [item["sort_order"] for item in body["data"]["sections"]]

    assert orders == sorted(orders)
    assert orders[0] == 10


def test_event_whitelist_and_visibility(client):
    body = client.get("/api/site/home").json()
    section = next(item for item in body["data"]["sections"] if item["key"] == "featured_events")
    events = section["value"]

    assert len(events) == 3
    for event in events:
        assert set(event) == {"id", "title", "start_at", "cover_url", "event_type"}
        assert "visibility" not in event
        assert "description_html" not in event
    assert "event-0004" not in [event["id"] for event in events]
    assert "event-0005" not in [event["id"] for event in events]


def test_events_sorted_by_start_at_ascending(client):
    body = client.get("/api/site/home").json()
    section = next(item for item in body["data"]["sections"] if item["key"] == "featured_events")
    stamps = [datetime.fromisoformat(event["start_at"]) for event in section["value"]]

    assert stamps == sorted(stamps)


def test_highlight_stats_takes_aggregate_value(client):
    body = client.get("/api/site/home").json()
    section = next(item for item in body["data"]["sections"] if item["key"] == "highlight_stats")
    stats = {item["stat_ref"]: item["value"] for item in section["value"]}

    assert stats["stat-member-total"] == 128
    assert stats["stat-deal-volume"] == 864200000
    assert stats["stat-event-count"] == 46


def test_missing_stat_ref_degrades_section(client):
    container = client.app.state.container
    from sqlalchemy import select

    from app.models.site import PageSection, PageSectionItem

    with container.session_factory() as session:
        section = session.execute(
            select(PageSection).where(PageSection.section_key == "highlight_stats")
        ).scalars().first()
        session.add(
            PageSectionItem(
                org_id=ORG_ID,
                site_id=SITE_ID,
                section_id=section.id,
                sort_order=9,
                payload={"stat_ref": "stat-missing-ref", "label": "缺失引用", "value": 0, "unit": "count"},
            )
        )
        session.commit()

    body = client.get("/api/site/home").json()
    assert "highlight_stats" in body["data"]["degraded"]


def test_activity_adapter_time_boundary():
    from app.services.activity import MockActivityAdapter

    now = datetime(2026, 12, 4, 9, 0, tzinfo=timezone.utc)
    events = [
        EventCard(id="a", title="刚刚结束", start_at=now, cover_url="u", event_type="x"),
        EventCard(id="b", title="一分钟后", start_at=now.replace(minute=1), cover_url="u", event_type="x"),
        EventCard(id="c", title="再晚一点", start_at=now.replace(minute=2), cover_url="u", event_type="x"),
        EventCard(id="d", title="第四场", start_at=now.replace(minute=3), cover_url="u", event_type="x"),
    ]
    adapter = MockActivityAdapter(events, now=now)

    result = adapter.list_public_upcoming()

    assert [item.id for item in result] == ["b", "c", "d"]


def test_cache_headers_present(client):
    response = client.get("/api/site/home")

    assert response.headers["etag"].startswith('W/"')
    assert "max-age=60" in response.headers["cache-control"]
    assert "stale-while-revalidate=30" in response.headers["cache-control"]
    assert response.headers["last-modified"]


def test_conditional_request_returns_304(client):
    first = client.get("/api/site/home")
    second = client.get("/api/site/home", headers={"If-None-Match": first.headers["etag"]})

    assert second.status_code == 304
    assert second.content == b""


def test_rate_limit_returns_429(tiny_limit_client):
    # 配额被夹具压到 3 次窗口，语义与生产一致：超限返回 429 + Retry-After
    limit = tiny_limit_client.app.state.container.settings.rate_limit
    for _ in range(limit):
        tiny_limit_client.get("/api/site/home")

    blocked = tiny_limit_client.get("/api/site/home")

    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "rate_limited"
    assert blocked.headers["Retry-After"]
