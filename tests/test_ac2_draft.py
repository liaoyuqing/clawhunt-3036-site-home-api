"""AC2：首页处于 draft 状态时接口不返回该版本内容。"""

from __future__ import annotations

DRAFT_MARKER = "DO-NOT-EXPOSE"


def test_draft_content_absent(client_with_draft):
    response = client_with_draft.get("/api/site/home")
    body = response.json()

    assert response.status_code == 200
    assert DRAFT_MARKER not in response.text
    keys = [item["key"] for item in body["data"]["sections"]]
    assert "draft_only_block" not in keys


def test_published_version_is_served(client_with_draft):
    body = client_with_draft.get("/api/site/home").json()

    assert body["meta"]["version"] == 3
    assert body["meta"]["page_title"] == "会员空间平台首页"


def test_newer_published_version_wins(client_with_draft):
    container = client_with_draft.app.state.container
    from datetime import timedelta

    from sqlalchemy import select

    from app.models.base import utcnow
    from app.models.site import SitePage

    with container.session_factory() as session:
        page = session.execute(select(SitePage).where(SitePage.status == "published")).scalars().first()
        page.published_at = utcnow() - timedelta(hours=1)
        session.commit()

    body = client_with_draft.get("/api/site/home").json()
    assert body["meta"]["version"] == 3


def test_draft_promoted_becomes_visible(client_with_draft):
    container = client_with_draft.app.state.container
    from datetime import timedelta

    from sqlalchemy import select

    from app.models.base import utcnow
    from app.models.site import SitePage

    with container.session_factory() as session:
        published = session.execute(select(SitePage).where(SitePage.status == "published")).scalars().first()
        published.status = "archived"
        published.published_at = published.published_at
        draft = session.execute(select(SitePage).where(SitePage.status == "draft")).scalars().first()
        draft.status = "published"
        draft.published_at = utcnow()
        session.commit()

    response = client_with_draft.get("/api/site/home")
    body = response.json()

    assert body["meta"]["version"] == 4
    keys = [item["key"] for item in body["data"]["sections"]]
    assert "draft_only_block" in keys


def test_no_published_version_returns_empty_sections(client):
    container = client.app.state.container
    from sqlalchemy import select

    from app.models.site import SitePage

    with container.session_factory() as session:
        page = session.execute(select(SitePage)).scalars().first()
        page.status = "draft"
        page.published_at = None
        session.commit()

    response = client.get("/api/site/home")
    body = response.json()

    assert response.status_code == 200
    assert body["data"]["sections"] == []
    assert body["meta"]["degraded"] == []


def test_draft_only_fields_never_leak(client_with_draft):
    """draft 独有的区块与字段名都不应出现在响应体任何位置。"""

    response = client_with_draft.get("/api/site/home")

    assert "draft_only_block" not in response.text
    assert DRAFT_MARKER not in response.text
    assert "草稿横幅" not in response.text
