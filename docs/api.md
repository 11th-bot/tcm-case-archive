# 接口清单

统一前缀 `/api`，统一响应：

```json
{ "code": 0, "message": null, "data": {} }
```

`code = 0` 表示成功，其余为业务错误，`message` 直接展示给用户。

需要登录的接口，请求头带 `X-User-Id`（登录接口返回的 id）。

---

## 健康检查

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 返回 `mysql` / `elasticsearch` 是否连通，`es_index` 为当前索引名 |

```json
{ "code": 0, "data": { "app": "ok", "mysql": true, "elasticsearch": true, "es_index": "tcm_cases" } }
```

---

## 账号

| 方法 | 路径 | 参数 | 说明 |
|---|---|---|---|
| POST | `/api/auth/register` | `username`、`password` | 用户名 ≥ 2 字符，密码 ≥ 6 位，成功后直接返回用户对象（等同登录） |
| POST | `/api/auth/login` | `username`、`password` | 失败返回 `code=401` |

---

## 医案台账

| 方法 | 路径 | 参数 | 说明 |
|---|---|---|---|
| GET | `/api/cases` | `q`、`dynasty`、`category`、`page`、`size` | 列表。`q` 用 LIKE 匹配标题、正文、医家、证型、出处、科别、朝代。`size` 上限 50 |
| GET | `/api/cases/<id>` | — | 详情。带 `X-User-Id` 时多返回 `favorited` |
| POST | `/api/cases` | JSON：`title`*、`content`*、`physician`、`dynasty`、`category`、`syndrome`、`source` | 新增。`*` 为必填。成功后自动单条写入 ES 索引 |
| PUT | `/api/cases/<id>` | 同上（整条提交，空值即清空） | 修改（**需登录**）。成功后同步更新 ES 索引 |
| DELETE | `/api/cases/<id>` | — | 删除（**需登录**）。MySQL 侧收藏 / 批注靠外键级联删除，ES 侧显式删文档 |

字段长度上限（服务端先校验，超长返回 `code=1` 并说明当前字数，不会落成 MySQL 的 503 错误）：
`title` 120、`physician` 50、`dynasty` 20、`category` 20、`syndrome` 120、`source` 200、`content` 15000 个字符。

新增 / 修改返回：

```json
{ "code": 0, "message": "新增成功",
  "data": { "case": { "id": 61, "title": "…", "content": "…" }, "indexed": true } }
```

`indexed=false` 表示 MySQL 已写入、但 ES 没同步（ES 未连接或索引未建立），`message` 会提示稍后在检索页点「重建索引」。
`case` 里的 `favorited` 字段是当前用户是否已收藏（未带 `X-User-Id` 时为 `false`）。

列表返回（`page` 超过总页数时会被钳到最后一页，不返回空列表）：

```json
{ "code": 0, "data": { "total": 60, "page": 1, "size": 8, "pages": 8, "items": [ ... ] } }
```

---

## 收藏

| 方法 | 路径 | 参数 | 说明 |
|---|---|---|---|
| POST | `/api/cases/<id>/favorite` | — | 切换收藏（需登录）。医案不存在返回 404。返回 `{"favorited": true/false}` |
| GET | `/api/favorites` | `page`、`size` | 当前用户收藏列表（需登录） |

---

## 批注

| 方法 | 路径 | 参数 | 说明 |
|---|---|---|---|
| GET | `/api/cases/<id>/notes` | — | 该医案的全部批注（公开）。医案不存在返回 404 |
| POST | `/api/cases/<id>/notes` | JSON：`note`*（≤ 5000 字符） | 写批注（需登录）。医案不存在返回 404 |

---

## 检索

| 方法 | 路径 | 参数 | 说明 |
|---|---|---|---|
| POST | `/api/sync` | — | **需登录**。全量重建索引：建临时索引 → 按 mapping 写入 MySQL 全部医案（库里取不到数据时退回 `cases_seed.json`）→ 校验条数 → 原子切换别名 `tcm_cases`，旧索引最后才删；中途失败只清理临时索引，线上索引不变 |
| GET | `/api/search` | `q`、`dynasty`、`category`、`page`、`size` | 原文全文检索。`q` 与 `dynasty`/`category` 至少给一个；只给筛选时按类浏览该批医案（`match_all` + filter） |

`/api/sync` 返回同步条数与数据源，便于确认台账新增的医案是否已进索引：

```json
{ "code": 0, "message": "同步完成：60 条（数据源 MySQL）",
  "data": { "synced": true, "count": 60, "source": "mysql" } }
```

未登录返回 HTTP 401 / `code=401`；ES 未连接时返回 `code=1`、HTTP 500，`message` 为「Elasticsearch 未连接，请先启动 ES 再同步」；
同步过程中失败则返回 `code=1`，`message` 形如「同步中断：写入 0 条、失败 60 条，旧索引保持不变」。

> 平时新增 / 修改 / 删除单条医案会自动同步索引，不需要调这个接口；首次建索引或改了 `INDEX_MAPPING` 才需要。

`q` 用空格分隔多个词，词之间按 **AND** 处理；`multi_match` 内部也设了 `operator: "and"`，防止"肝郁脾虚"被拆成单字后乱命中。

检索覆盖的字段与权重：

| 字段 | 类型 | 权重 | 说明 |
|---|---|---|---|
| `title` | text (ik_max_word) | 3 | 病名/证名 |
| `physician.text` | text (ik_max_word) | 2 | 医家，搜"张仲景"能命中 |
| `physician.ngram` | text (2 字滑窗 ngram) | 1.5 | 医家部分名，搜"仲景"也能命中"张仲景" |
| `syndrome.text` | text (ik_max_word) | 2 | 证型 |
| `content` | text (ik_max_word) | 1 | 医案原文（课题主检索对象） |
| `source.text` | text (ik_max_word) | 1 | 出处/书名 |
| `category` | keyword | 1 | 直接输"内科"也能命中，不必去点筛选 |
| `dynasty` | keyword | 1 | 同上，输"宋"命中宋代医案 |

`physician` / `syndrome` / `source` 的主字段仍是 `keyword`（筛选、精确匹配用），
另挂一个 `ik_max_word` 分词子字段 `.text` 供检索——`keyword` 本身不分词，不加子字段时搜"仲景"永远 0 条。
`physician` 还多挂一个 `ngram`（`min_gram = max_gram = 2`）子字段：`ik_max_word` 把「张仲景」切成一个整词，只输「仲景」仍命不中，
按 2 字滑窗切出 `张仲 / 仲景` 后即可命中；该字段命中时高亮由后端按检索词子串手工标注（`highlight_physician`）。

返回比台账多这些字段：

```json
{
  "engine": "elasticsearch",          // ES 未连接时是 "mysql-fallback"
  "items": [
    {
      "id": 3,
      "title": "肝郁脾虚 逍遥散证",
      "highlight_title": "<em class=\"hl\">肝</em><em class=\"hl\">郁</em>脾虚 逍遥散证",
      "highlight_content": "此<em class=\"hl\">肝</em><em class=\"hl\">郁</em>日久，木不疏土…",
      "highlight_physician": "<em class=\"hl\">张仲景</em>",   // 命中在医家时就高亮该字段
      "highlight_syndrome": null,
      "score": 6.294
    }
  ]
}
```

`highlight_*` 是后端拼好的 HTML，前端直接插入、不要再转义。

但后端拼的这段不是原文原样：原文先经过 `html.escape`，只有命中词被包成 `<em class="hl">`。
所以用户录入的 `<img onerror=...>` 在检索结果里只会显示成文字，不会被当成代码执行。

---

## 看板

| 方法 | 路径 | 返回 |
|---|---|---|
| GET | `/api/stats/overview` | `{"cases": 60, "physicians": 32, "dynasties": 7, "source": "elasticsearch"}` |
| GET | `/api/stats/dynasty` | `{"dimension": "dynasty", "total": 60, "source": "elasticsearch", "buckets": [{"name": "清", "count": 19}, ...]}` |
| GET | `/api/stats/category` | 同上，维度为科别 |

统计优先走 Elasticsearch 聚合（`terms` / `cardinality`，排除空字段），与检索同一份索引；
ES 未连接或索引未建时自动退回 MySQL `GROUP BY`，此时 `source` 为 `"mysql"`，返回结构不变。

---

## 错误码约定

| code | HTTP | 含义 |
|---|---|---|
| 0 | 200 | 成功 |
| 1 | 400 | 参数校验失败（字段为空 / 超长、用户名太短、用户名已存在等） |
| 401 | 401 | 未登录 / 账号密码错误（未登录的写操作、需要登录的 `/api/sync`） |
| 404 | 404 | 资源不存在（医案不存在、接口不存在） |
| 405 | 405 | 请求方法不允许（同样返回统一 JSON，不是 HTML 错误页） |
| 500 | 500 | 服务器内部错误（未捕获异常，已写后端控制台日志） |
| 503 | 503 | MySQL 连接或执行失败 |
