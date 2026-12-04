"""产业方向统计的物化快照表；highlight_stats 的 stat_ref 在这里聚合取值。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import AuditMixin, Base, new_id


class IndustryStatMetric(AuditMixin, Base):
    __tablename__ = "industry_stat_metric"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    stat_ref: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    label: Mapped[str] = mapped_column(String(64), nullable=False)
    metric_key: Mapped[str] = mapped_column(String(48), nullable=False)
    period_label: Mapped[str] = mapped_column(String(16), nullable=False)
    value_int: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    unit: Mapped[str] = mapped_column(String(16), nullable=False, default="count")
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
