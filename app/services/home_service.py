"""首页聚合读取：已发布版本 -> 有序区块 -> 下游取值 -> 降级 -> 体积裁剪。

设计要点：
1. 只读取 status='published' 的页面版本；同一 slug 取 published_at 最新的一版，
   draft 版本的行与区块在查询条件里就被排除，不会出现在任何响应分支。
2. 每个区块的下游取值互相隔离：活动模块或统计聚合抛错，只把该区块值置 null 并把区块 key
   记进 data.degraded，其余区块照常返回，整体仍是 200。
3. 序列化后按 trim_priority 从低到高裁剪，直到不超过体积上限；被裁的区块记进 data.trimmed。
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.base import utcnow
from app.models.site import PageSection, PageSectionItem, SitePage
from app.services import stats as stats_service
from app.services.activity import ActivityProvider

logger = logging.getLogger("site_home.service")

# 无已发布版本时用于填充 generated_at 的固定时间戳（2001-09-09T01:46:40Z）
FALLBACK_STAMP = datetime(2001, 9, 9, 1, 46, 40, tzinfo=timezone.utc)

HOME_PAGE_TYPE = "home"
SUMMARY_MAX_CHARS = 120
SECTION_EVENTS = "featured_events"
SECTION_STATS = "highlight_stats"
MODE_AUTO = "auto"
STAT_REF_KEY = "stat_ref"


@dataclass
class SectionResult:
    section_id: str
    key: str
    type: str
    title: str
    sort_order: int
    trim_priority: int
    value: list[dict[str, Any]] | None
    degraded: bool = False
    trimmed: bool = False

    def to_document(self) -> dict[str, Any]:
        return {
            "id": self.section_id,
            "key": self.key,
            "type": self.type,
            "title": self.title,
            "sort_order": self.sort_order,
            "value": None if self.value is None else list(self.value),
        }


@dataclass
class HomePayload:
    page: SitePage | None
    sections: list[SectionResult] = field(default_factory=list)
    generated_at: datetime = field(default_factory=utcnow)

    @property
    def degraded(self) -> list[str]:
        return [item.key for item in self.sections if item.degraded]

    @property
    def trimmed(self) -> list[str]:
        return [item.key for item in self.sections if item.trimmed]

    def to_document(self) -> dict[str, Any]:
        page = self.page
        return {
            "data": {
                "sections": [item.to_document() for item in self.sections],
                "degraded": self.degraded,
                "trimmed": self.trimmed,
            },
            "meta": {
                "page_id": page.id if page else "",
                "page_slug": page.slug if page else "",
                "page_title": page.title if page else "",
                "version": page.version if page else 0,
                "published_at": page.published_at.isoformat() if page and page.published_at else None,
                # 与 data.degraded / data.trimmed 同值的兼容镜像，供只在 meta 里读的旧客户端使用
                "degraded": self.degraded,
                "trimmed": self.trimmed,
                "generated_at": self.generated_at.isoformat(),
            },
        }

    def to_json_bytes(self) -> bytes:
        document = self.to_document()
        return json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def truncate_summary(text: str, limit: int = SUMMARY_MAX_CHARS) -> str:
    """摘要按字符截断，避免整段描述把响应体撑爆。"""

    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def _image_of(payload: dict[str, Any]) -> dict[str, Any] | None:
    image = payload.get("image")
    if not isinstance(image, dict):
        return None
    url = image.get("url")
    width = image.get("width")
    height = image.get("height")
    if not isinstance(url, str) or not url:
        return None
    if not isinstance(width, int) or not isinstance(height, int):
        return None
    return {"url": url, "width": width, "height": height}


def card_of(item: PageSectionItem) -> dict[str, Any]:
    payload: dict[str, Any] = item.payload or {}
    return {
        "id": str(payload.get("id") or item.id),
        "title": str(payload.get("title", "")),
        "summary": truncate_summary(str(payload.get("summary", ""))),
        "image": _image_of(payload),
        "link_url": str(payload.get("link_url", "")),
    }


def stat_item_of(row: Any, stat_ref: str) -> dict[str, Any]:
    return {
        "stat_ref": stat_ref,
        "label": row.label,
        "value": int(row.value_int),
        "unit": row.unit,
    }


def load_published_page(
    session: Session,
    *,
    org_id: str,
    site_id: str,
    page_type: str = HOME_PAGE_TYPE,
) -> SitePage | None:
    """取该 page_type 下 published_at 最新的一个已发布版本；没有则返回 None。"""

    stmt = (
        select(SitePage)
        .where(
            SitePage.org_id == org_id,
            SitePage.site_id == site_id,
            SitePage.page_type == page_type,
            SitePage.status == "published",
            SitePage.deleted_at.is_(None),
        )
        .options(
            selectinload(SitePage.sections).selectinload(PageSection.items),
        )
        .order_by(SitePage.published_at.desc(), SitePage.version.desc())
        .limit(1)
    )
    return session.execute(stmt).scalars().first()


def build_section_value(
    section: PageSection,
    *,
    activity_provider: ActivityProvider,
    stat_rows: dict[str, list[Any]],
) -> list[dict[str, Any]]:
    """按区块类型取值；异常由调用方捕获并降级。"""

    if section.section_type == SECTION_EVENTS and section.mode == MODE_AUTO:
        events = activity_provider.list_public_upcoming()
        return [event.as_public_dict() for event in events]

    if section.section_type == SECTION_STATS:
        collected: list[dict[str, Any]] = []
        for item in section.items:
            payload = item.payload or {}
            stat_ref = payload.get(STAT_REF_KEY)
            if not stat_ref:
                collected.append(
                    {
                        "stat_ref": "",
                        "label": str(payload.get("label", "")),
                        "value": int(payload.get("value", 0)),
                        "unit": str(payload.get("unit", "count")),
                    }
                )
                continue
            rows = stat_rows.get(str(stat_ref), [])
            if not rows:
                raise LookupError(f"stat_ref {stat_ref} has no aggregate row")
            collected.append(stat_item_of(rows[0], str(stat_ref)))
        return collected

    return [card_of(item) for item in section.items]


def collect_stat_rows(session: Session, page: SitePage, *, org_id: str, site_id: str) -> dict[str, list[Any]]:
    refs: list[str] = []
    for section in page.sections:
        if section.section_type != SECTION_STATS:
            continue
        for item in section.items:
            payload = item.payload or {}
            stat_ref = payload.get(STAT_REF_KEY)
            if stat_ref:
                refs.append(str(stat_ref))
    return stats_service.aggregate(session, org_id=org_id, site_id=site_id, stat_refs=refs)


def assemble(
    session: Session,
    *,
    org_id: str,
    site_id: str,
    activity_provider: ActivityProvider,
    page_type: str = HOME_PAGE_TYPE,
) -> HomePayload:
    page = load_published_page(session, org_id=org_id, site_id=site_id, page_type=page_type)
    # generated_at 取该已发布版本的发布时间：同一版本多次请求必须给出同一响应体，
    # 否则 ETag 每次都变，客户端永远命中不了 304。
    payload = HomePayload(
        page=page,
        generated_at=(page.published_at if page and page.published_at else FALLBACK_STAMP),
    )
    if page is None:
        return payload

    try:
        stat_rows = collect_stat_rows(session, page, org_id=org_id, site_id=site_id)
    except Exception:  # noqa: BLE001 - 统计侧整体不可用时逐区块降级
        stat_rows = {}

    enabled = [section for section in page.sections if section.is_enabled]
    enabled.sort(key=lambda section: (section.sort_order, section.section_key))

    for section in enabled:
        result = SectionResult(
            section_id=section.id,
            key=section.section_key,
            type=section.section_type,
            title=section.title,
            sort_order=section.sort_order,
            trim_priority=section.trim_priority,
            value=[],
        )
        try:
            result.value = build_section_value(
                section, activity_provider=activity_provider, stat_rows=stat_rows
            )
        except Exception as exc:  # noqa: BLE001 - 单个区块失败必须降级，不允许冒泡成 5xx
            result.value = None
            result.degraded = True
            logger.warning("section degraded: key=%s type=%s reason=%s", section.section_key, section.section_type, exc)
        payload.sections.append(result)
    return payload


def fit_to_budget(payload: HomePayload, max_bytes: int) -> HomePayload:
    """按 trim_priority 升序裁剪区块条目，直到序列化后不超过 max_bytes。

    先整块裁，再逐条裁；每次缩减都重新序列化，保证判定用的是真实字节数。
    """

    if max_bytes <= 0 or len(payload.to_json_bytes()) <= max_bytes:
        return payload

    candidates = sorted(
        (item for item in payload.sections if item.value),
        key=lambda item: (item.trim_priority, -item.sort_order),
    )
    for section in candidates:
        while section.value and len(payload.to_json_bytes()) > max_bytes:
            section.value.pop()
            section.trimmed = True
        if section.trimmed and not section.value:
            section.value = []
        if len(payload.to_json_bytes()) <= max_bytes:
            return payload
    return payload
