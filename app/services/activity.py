"""活动模块公开查询适配器。

真实活动模块由另一张工单提供，本单先交付同接口的 mock：
- 只返回最近 3 场 visibility=public 且 start_at 晚于当前时刻的活动；
- 每场只透出 id / title / start_at / cover_url / event_type 五个字段（白名单见 as_public_dict）。

对接真实模块时实现 ActivityProvider 协议，并在 app/main.py 的 build_container 里替换
activity_provider 即可，路由与聚合逻辑不感知数据来源。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol, runtime_checkable

from app.models.base import utcnow

PUBLIC_EVENT_LIMIT = 3
EVENT_FIELDS = ("id", "title", "start_at", "cover_url", "event_type")
VISIBILITY_PUBLIC = "public"


class ActivityUnavailable(RuntimeError):
    """活动模块不可用（超时、5xx、契约不符）。触发区块降级而不是 5xx。"""


@dataclass(frozen=True)
class EventCard:
    id: str
    title: str
    start_at: datetime
    cover_url: str
    event_type: str
    visibility: str = VISIBILITY_PUBLIC
    description_html: str = ""

    def as_public_dict(self) -> dict[str, object]:
        """白名单五字段；description_html、visibility 等内部字段一律不出网。"""

        return {
            "id": self.id,
            "title": self.title,
            "start_at": self.start_at.isoformat(),
            "cover_url": self.cover_url,
            "event_type": self.event_type,
        }


@runtime_checkable
class ActivityProvider(Protocol):
    def list_public_upcoming(self, limit: int = PUBLIC_EVENT_LIMIT) -> Sequence[EventCard]:
        ...


class MockActivityAdapter:
    """进程内活动数据源；raise_error=True 时模拟活动模块不可用（AC1）。"""

    def __init__(
        self,
        events: Sequence[EventCard] | None = None,
        *,
        raise_error: bool = False,
        now: datetime | None = None,
    ) -> None:
        self._events = list(events or [])
        self._raise_error = raise_error
        self._now = now

    def now(self) -> datetime:
        return self._now or utcnow()

    def list_public_upcoming(self, limit: int = PUBLIC_EVENT_LIMIT) -> Sequence[EventCard]:
        if self._raise_error:
            raise ActivityUnavailable("activity module unavailable")
        now = self.now()
        upcoming = [
            item for item in self._events if item.visibility == VISIBILITY_PUBLIC and item.start_at > now
        ]
        upcoming.sort(key=lambda item: item.start_at)
        return upcoming[: max(limit, 0)]
