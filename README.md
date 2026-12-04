# 会员空间平台 · 官网首页聚合读取接口（S4-SITE-007）

一次请求返回已发布首页的全部区块，按 `sort_order` 排序；某个下游失败时只让该区块的 `value` 变成
`null` 并把区块 key 记进 `data.degraded`，整个接口仍然返回 200。响应体压在上限内，图片只给地址与宽高。

- 接口：`GET /api/site/home`
- 技术栈：Python 3.11+ / FastAPI / SQLAlchemy 2 / Alembic / PostgreSQL 16（部署时）/ SQLite（本地与测试）
- 交付物对应：接口代码、活动查询 mock 适配器、pytest 测试、OpenAPI 文档、本 README（含对接点）

## 一、依赖与运行环境

| 项 | 版本 / 说明 |
| --- | --- |
| Python | 3.11 及以上（开发与实测用 3.11.9） |
| FastAPI | 0.115.6 |
| SQLAlchemy | 2.0.36（2.x 声明式，`Mapped[]` 注解） |
| Alembic | 1.14.0 |
| 数据库 | 本地/测试 SQLite（进程序列化即可）；部署 PostgreSQL 16，驱动 `psycopg` 3.2.3 |
| 测试 | pytest 8.4.2 + httpx 0.27.2（`TestClient` 走 ASGI，不需要起端口） |

安装与自检：

```bash
python -m pip install -r requirements.txt
python -m pytest -q
```

预期输出：`27 passed`（用例分布见第五节 AC 对照表）。

建表与种子数据（默认写当前目录下的 SQLite 文件，可用 `SITE_DATABASE_URL` 换成 PostgreSQL）：

```bash
python -m app.cli init-db
python -m app.cli seed
python -m app.cli report
```

`report` 打印一行 JSON，形如：

```json
{"sections": 9, "degraded": [], "trimmed": [], "bytes": 27762}
```

`seed` 会先清空本组织/站点下的示例数据再写入，因此可以重复执行，不会因唯一键冲突失败；`report` 内部同样按「先重置再种子」的方式取数，清空后连续跑多次结果一致。

生成的 `site_home.db` 是本地运行产物，由 `init-db` 按需创建，已在 `.gitignore` 中忽略，不进版本库；正式环境用下面的 Alembic 迁移，DSN 从 `SITE_DATABASE_URL` 读。

部署环境用 Alembic 建表，DSN 只从环境变量读：

```bash
python -m alembic upgrade head
```

### 环境变量（配置只从环境变量读取，仓库内不含任何口令）

| 变量 | 缺省 | 作用 |
| --- | --- | --- |
| `SITE_DATABASE_URL` | `sqlite+pysqlite:///./site_home.db` | 数据库 DSN |
| `SITE_DEFAULT_ORG_ID` | 空（缺省与 site 相同） | 未传 `org_id` 时使用的组织 |
| `SITE_DEFAULT_SITE_ID` | `site-demo-hub` | 未传 `site_id` 时使用的站点 |
| `SITE_MAX_RESPONSE_BYTES` | `51200` | 响应体上限，超限按区块裁剪 |
| `SITE_CACHE_MAX_AGE` | `60` | `Cache-Control: max-age` |
| `SITE_CACHE_SWR` | `30` | `stale-while-revalidate` |
| `SITE_RATE_LIMIT` | `600` | 限流窗口内允许的请求数 |
| `SITE_RATE_LIMIT_WINDOW_SECONDS` | `60` | 限流窗口秒数 |

## 二、目录结构

```
app/
  api/site_home.py          GET /api/site/home 路由
  services/home_service.py  已发布版本读取、区块取值、降级、体积裁剪
  services/activity.py      活动模块适配器协议 + mock 实现
  services/stats.py         产业方向统计聚合读取
  middleware/cache_headers.py  ETag / Last-Modified / Cache-Control 与 304
  middleware/rate_limit.py     固定窗口限流与 429
  models/                   site_page / page_section / page_section_item / industry_stat_metric
  seed.py                   虚构种子数据（含 draft 与 published 两版同在）
alembic/versions/0001_site_home.py  建表迁移
docs/openapi-home.yaml    对外接口契约
docs/checks/ac-states.txt AC 状态对照（机器可读）
scripts/selfcheck.py      不依赖 pytest 的自检脚本
tests/                    pytest 用例（AC1 / AC2 / AC3 / 契约）
tests/reports/            各 AC 的实跑日志
```

## 三、接口契约要点

响应结构：

```json
{
  "data": {
    "sections": [
      {"id": "...", "key": "featured_events", "type": "featured_events",
       "title": "近期活动", "sort_order": 20,
       "value": [{"id": "...", "title": "...", "start_at": "...", "cover_url": "...", "event_type": "..."}]}
    ],
    "degraded": [],
    "trimmed": []
  },
  "meta": {
    "page_id": "...", "page_slug": "home", "page_title": "...", "version": 3,
    "published_at": "...", "degraded": [], "trimmed": [], "generated_at": "..."
  }
}
```

- **只读已发布版本**：查询条件固定 `status = 'published' AND deleted_at IS NULL`，同一
  `page_type` 按 `published_at DESC, version DESC` 取一版。draft 版本的行根本不出现在结果集里，
  因此它的区块与字段不可能泄漏到响应。
- **没有已发布版本**：返回 200，`data.sections` 为空数组，`data.degraded` 为空数组，不抛 404。
- **降级**：区块取值抛任何异常（活动模块超时、统计条目缺失等），该区块 `value` 置 `null`，
  key 记进 `data.degraded`，其余区块照常返回，HTTP 仍是 200。降级值为 `null`，不是 `{}` 或 `[]`。
  `meta.degraded` 与 `data.degraded` 同值，供只读 `meta` 的旧客户端使用。
- **体积**：序列化后超过 `SITE_MAX_RESPONSE_BYTES` 时，按区块 `trim_priority` 升序逐条裁剪，
  被裁的区块 key 记进 `data.trimmed`（同 `meta.trimmed`）；每次裁剪都重新序列化，判定的是真实字节数。
- **缓存头**：`ETag`（弱校验，响应体 sha256 前 16 位）、`Last-Modified`（该版本页面发布时间，
  截到秒）、`Cache-Control: public, max-age=60, stale-while-revalidate=30`；`If-None-Match` 命中回 304。
- **限流**：固定窗口，按 `X-Forwarded-For` 第一段（缺省用连接地址）计数，超限返回 429 +
  `Retry-After` + `X-RateLimit-Remaining`。

## 四、与 S4-SITE-002 的对接点

本单的缓存头与限流按 S4-SITE-002 的约定实现为独立中间件，**接站时不需要改路由**，只需保证两处共享同一份约定：

1. **缓存头中间件**：`app/middleware/cache_headers.py` 的 `CacheHeaderMiddleware`。
   - 作用范围：`/api/site` 前缀下的 `GET/HEAD` 且状态码 200 的响应。
   - 三个头与 S4-SITE-002 同义：`ETag` 为响应体摘要的弱校验、`Last-Modified` 取内容生成时间、
     `Cache-Control` 带 `stale-while-revalidate`。
   - 站内若已由 S4-SITE-002 统一挂载，直接复用该中间件实例，避免两个入口各自写一套头。
   - `generated_at` 故意取**该已发布版本的发布时间**而不是请求时刻：同一版本多次请求必须给出同一
     响应体，否则 ETag 每次都变，客户端永远命中不了 304。新版本发布后 `published_at` 变，ETag 自动变。
2. **限流中间件**：`app/middleware/rate_limit.py` 的 `RateLimitMiddleware` + `FixedWindowRateLimiter`。
   - 阈值与窗口来自环境变量，与 S4-SITE-002 对齐即可共享同一套配额口径。
   - 进程内字典实现用于本地与测试；多实例部署时把 `FixedWindowRateLimiter` 换成同签名的 Redis 实现，
     中间件构造参数与 429 响应结构保持不变——这是与 S4-SITE-002 约定的稳定边界。
   - `/healthz`、`/docs`、`/openapi.json` 不计入限流。
3. **未实现部分**：本单按需求「复用 S4-SITE-002 的缓存头与限流」以接口桩实现（中间件模块 + 桩替身），
   不引入新的 Redis 依赖；上线时只需替换 limiter 实现并复用已有的中间件挂载点。

## 五、活动模块对接点

```
app/services/activity.py
  ActivityProvider (Protocol)      list_public_upcoming(limit: int = 3) -> Sequence[EventCard]
  MockActivityAdapter              本单交付的 mock 实现
  EventCard.as_public_dict()       白名单五字段序列化
```

真实活动模块由另一张工单提供。接入步骤：

1. 新建一个类实现 `ActivityProvider`，在 `list_public_upcoming` 内调用活动模块的公开查询接口
   （语义：`visibility=public` 且 `start_at > now`，按 `start_at` 升序取前 3 条）；
2. 把结果映射成 `EventCard`，**只保留** `id / title / start_at / cover_url / event_type`；
   富文本描述、内部可见性、报名人数等字段不要带出来（`as_public_dict` 已做白名单，多余字段不会出网）；
3. 在 `app/main.py` 的 `create_app` 里通过 `build_container(settings, activity_provider=<你的实现>)`
   替换 provider，路由与聚合逻辑不感知数据来源；
4. 活动模块故障时抛 `ActivityUnavailable`（或任何异常），服务会自动降级为
   `featured_events.value = null` + `data.degraded = ["featured_events"]`（`meta.degraded` 同值），接口仍 200。

时间比较一律用带时区的 `datetime`（`start_at > now`），不要按字符串比较：种子数据里
`now = 09:00Z` 时，`09:00` 的场次被排除、`09:01` 起的三场按升序入选，用例
`test_activity_adapter_time_boundary` 固定了这条边界。

## 六、验收标准逐条对应

| AC | 内容 | 用例 | 证据 |
| --- | --- | --- | --- |
| AC1 | 活动 mock 抛异常时返回 200 且 degraded 含 featured_events | `tests/test_ac1_degraded.py`（6 条） | `tests/reports/ac1-degraded.txt` |
| AC2 | 首页为 draft 状态时不返回该版本内容 | `tests/test_ac2_draft.py`（6 条） | `tests/reports/ac2-draft.txt` |
| AC3 | 种子数据下响应体小于 50KB | `tests/test_ac3_size.py`（6 条） | `tests/reports/ac3-size.txt` |
| 契约 | 区块顺序、活动白名单、统计取值、缓存头、限流 | `tests/test_contract.py`（9 条） | `tests/reports/contract.txt` |

复跑单组用例：

```bash
python -m pytest tests/test_ac1_degraded.py -v
python -m pytest tests/test_ac2_draft.py -v
python -m pytest tests/test_ac3_size.py -v
python -m pytest tests/test_contract.py -v
```

## 七、数据与保密

- 全部种子数据为虚构内容：会员企业、活动、统计值、图片地址均为示例，不含任何真实企业或个人资料。
- 交付物中不出现客户名称；配置与密钥只从环境变量读取，仓库内不含任何凭据。
- 图片地址使用示例媒体域，只作演示用途，不指向真实资源。

## 八、已知边界

- 活动模块为 mock，真实联调需在对方接口就绪后替换 provider（见第五节）。
- 限流为进程内固定窗口，多实例部署需换 Redis 实现（见第四节）。
- 体积裁剪按区块 `trim_priority` 升序裁条目；单条超长内容应在写入侧限制，不靠接口层兜底。
