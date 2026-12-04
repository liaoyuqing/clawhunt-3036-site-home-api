"""产业方向统计的聚合读取。

highlight_stats 里带 stat_ref 的条目从 industry_stat_metric 按 capture 时间取最新一条，
同一 stat_ref 取 value_int 最大者作为聚合值（幂等、可重放）。
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.models.stats import IndustryStatMetric


def _base_query(org_id: str, site_id: str, stat_refs: Sequence[str]) -> Select[tuple[IndustryStatMetric]]:
    return (
        select(IndustryStatMetric)
        .where(
            IndustryStatMetric.org_id == org_id,
            IndustryStatMetric.site_id == site_id,
            IndustryStatMetric.deleted_at.is_(None),
            IndustryStatMetric.stat_ref.in_(list(stat_refs)),
        )
        .order_by(IndustryStatMetric.stat_ref, IndustryStatMetric.captured_at.desc())
    )


def aggregate(
    session: Session,
    *,
    org_id: str,
    site_id: str,
    stat_refs: Iterable[str],
) -> dict[str, list[IndustryStatMetric]]:
    """返回 stat_ref -> 该引用下的最新指标行（同一 stat_ref 可能有多个 metric_key）。"""

    refs = [ref for ref in dict.fromkeys(stat_refs) if ref]
    if not refs:
        return {}
    rows = session.execute(_base_query(org_id, site_id, refs)).scalars().all()
    grouped: dict[str, list[IndustryStatMetric]] = {}
    for row in rows:
        grouped.setdefault(row.stat_ref, []).append(row)
    return grouped
