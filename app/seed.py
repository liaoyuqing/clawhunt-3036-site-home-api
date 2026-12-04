"""虚构种子数据：一个已发布首页版本 + 一个 draft 版本 + 产业方向统计 + 活动样本。

全部数据为虚构内容，不含任何真实企业或个人资料。
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.models.base import utcnow
from app.models.site import PageSection, PageSectionItem, SitePage
from app.models.stats import IndustryStatMetric
from app.services.activity import EventCard

ORG_ID = "org-demo-hub"
SITE_ID = "site-demo-hub"
BANNER_IMAGE = "https://cdn.example-media.test/home/hero-1920x640.webp"
CARD_IMAGE = "https://cdn.example-media.test/home/card-640x360.webp"
EVENT_IMAGE = "https://cdn.example-media.test/events/cover-1200x675.webp"

CARD_SECTIONS = (
    ("member_logos", "members", "会员企业"),
    ("resource_cards", "cards", "产业资源"),
    ("policy_news", "news", "政策速递"),
    ("service_cases", "cases", "服务案例"),
    ("partner_network", "partners", "生态伙伴"),
    ("space_scenes", "scenes", "空间场景"),
)

DRAFT_ONLY_TITLE = "草稿版本未发布区块标题-DO-NOT-EXPOSE"


def _cards(section_key: str, count: int = 10) -> list[dict]:
    items: list[dict] = []
    for index in range(1, count + 1):
        items.append(
            {
                "id": f"{section_key}-{index:02d}",
                "title": f"{section_key} 第 {index} 条示例标题",
                "summary": (
                    f"这是 {section_key} 的第 {index} 条虚构摘要，用于验证首页聚合接口在"
                    "种子数据下的序列化体积与字段白名单，正文不超过一百二十个字符。"
                ),
                "image": {"url": CARD_IMAGE, "width": 640, "height": 360},
                "link_url": f"https://portal.example-demo.test/{section_key}/{index:02d}",
            }
        )
    return items


def _section(session: Session, page: SitePage, *, key: str, section_type: str, title: str,
             sort_order: int, mode: str = "manual", trim_priority: int = 100) -> PageSection:
    section = PageSection(
        org_id=page.org_id,
        site_id=page.site_id,
        page_id=page.id,
        section_key=key,
        section_type=section_type,
        title=title,
        sort_order=sort_order,
        mode=mode,
        trim_priority=trim_priority,
        is_enabled=True,
    )
    session.add(section)
    session.flush()
    return section


def _fill(session: Session, section: PageSection, payloads: list[dict]) -> None:
    for order, payload in enumerate(payloads):
        session.add(
            PageSectionItem(
                org_id=section.org_id,
                site_id=section.site_id,
                section_id=section.id,
                sort_order=order,
                payload=payload,
            )
        )


def build_published_page(session: Session) -> SitePage:
    now = utcnow()
    page = SitePage(
        org_id=ORG_ID,
        site_id=SITE_ID,
        page_type="home",
        slug="home",
        title="会员空间平台首页",
        status="published",
        version=3,
        published_at=now - timedelta(hours=6),
    )
    session.add(page)
    session.flush()

    hero = _section(session, page, key="hero_banner", section_type="banner", title="首页横幅", sort_order=10)
    _fill(
        session,
        hero,
        [
            {
                "id": "hero-01",
                "title": "把资源对接做成日常",
                "summary": "会员空间平台的首页横幅示例文案。",
                "image": {"url": BANNER_IMAGE, "width": 1920, "height": 640},
                "link_url": "https://portal.example-demo.test/about",
            }
        ],
    )

    events = _section(
        session, page, key="featured_events", section_type="featured_events",
        title="近期活动", sort_order=20, mode="auto",
    )
    _fill(session, events, [])

    stats = _section(
        session, page, key="highlight_stats", section_type="highlight_stats",
        title="产业数据", sort_order=30,
    )
    _fill(
        session,
        stats,
        [
            {"stat_ref": "stat-member-total", "label": "会员企业", "value": 0, "unit": "count"},
            {"stat_ref": "stat-deal-volume", "label": "年度对接金额", "value": 0, "unit": "fen"},
            {"stat_ref": "stat-event-count", "label": "年度活动场次", "value": 0, "unit": "count"},
        ],
    )

    order = 40
    for key, section_type, title in CARD_SECTIONS:
        section = _section(
            session, page, key=key, section_type=section_type, title=title,
            sort_order=order, trim_priority=10 if key == "space_scenes" else 100,
        )
        _fill(session, section, _cards(key))
        order += 10

    return page


def build_draft_page(session: Session, published: SitePage) -> SitePage:
    """同一 slug 的 draft 版本：带一个只存在于草稿的区块，用于 AC2。"""

    draft = SitePage(
        org_id=published.org_id,
        site_id=published.site_id,
        page_type=published.page_type,
        slug=published.slug,
        title="会员空间平台首页（草稿）",
        status="draft",
        version=4,
        published_at=None,
    )
    session.add(draft)
    session.flush()

    section = _section(
        session, draft, key="draft_only_block", section_type="notice",
        title=DRAFT_ONLY_TITLE, sort_order=5,
    )
    _fill(
        session,
        section,
        [
            {
                "id": "draft-only-01",
                "title": DRAFT_ONLY_TITLE,
                "summary": DRAFT_ONLY_TITLE,
                "image": None,
                "link_url": "",
            }
        ],
    )
    hero = _section(session, draft, key="hero_banner", section_type="banner", title="首页横幅", sort_order=10)
    _fill(
        session,
        hero,
        [
            {
                "id": "hero-draft-01",
                "title": DRAFT_ONLY_TITLE,
                "summary": "草稿横幅",
                "image": {"url": BANNER_IMAGE, "width": 1920, "height": 640},
                "link_url": "https://portal.example-demo.test/draft",
            }
        ],
    )
    return draft


def build_stats(session: Session) -> list[IndustryStatMetric]:
    captured = utcnow() - timedelta(hours=2)
    rows = [
        ("stat-member-total", "会员企业", "member_total", 128, "count", 30),
        ("stat-deal-volume", "年度对接金额", "deal_volume_fen", 864200000, "fen", 20),
        ("stat-event-count", "年度活动场次", "event_count", 46, "count", 10),
    ]
    created: list[IndustryStatMetric] = []
    for stat_ref, label, metric_key, value, unit, order in rows:
        metric = IndustryStatMetric(
            org_id=ORG_ID,
            site_id=SITE_ID,
            stat_ref=stat_ref,
            label=label,
            metric_key=metric_key,
            period_label="2026年度",
            value_int=value,
            unit=unit,
            captured_at=captured,
            sort_order=order,
        )
        session.add(metric)
        created.append(metric)
    return created


def build_events(now=None) -> list[EventCard]:
    moment = now or utcnow()
    return [
        EventCard(
            id="event-0001",
            title="产业链供需对接会（虚构）",
            start_at=moment + timedelta(days=3, hours=2),
            cover_url=EVENT_IMAGE,
            event_type="matchmaking",
            visibility="public",
            description_html="<div>不应出现在首页响应里的富文本</div>",
        ),
        EventCard(
            id="event-0002",
            title="会员开放日（虚构）",
            start_at=moment + timedelta(days=1),
            cover_url=EVENT_IMAGE,
            event_type="open_day",
        ),
        EventCard(
            id="event-0003",
            title="产业趋势沙龙（虚构）",
            start_at=moment + timedelta(days=9),
            cover_url=EVENT_IMAGE,
            event_type="salon",
        ),
        EventCard(
            id="event-0004",
            title="内部复盘会（不公开）",
            start_at=moment + timedelta(days=2),
            cover_url=EVENT_IMAGE,
            event_type="internal",
            visibility="private",
        ),
        EventCard(
            id="event-0005",
            title="已结束的活动（虚构）",
            start_at=moment - timedelta(days=2),
            cover_url=EVENT_IMAGE,
            event_type="salon",
        ),
    ]


def reset_demo_data(session: Session) -> None:
    """清掉本组织/站点下的示例数据，让种子脚本可重复执行（重复跑不撞唯一键）。"""

    for model in (PageSectionItem, PageSection, SitePage, IndustryStatMetric):
        session.execute(delete(model).where(model.org_id == ORG_ID, model.site_id == SITE_ID))
    session.flush()


def seed_all(session: Session) -> dict[str, object]:
    reset_demo_data(session)
    published = build_published_page(session)
    draft = build_draft_page(session, published)
    build_stats(session)
    session.commit()
    return {"published": published, "draft": draft, "events": build_events()}
