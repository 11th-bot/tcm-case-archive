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
| POST | `/api/cases` | JSON：`title`*、`content`*、`physician`、`dynasty`、`category`、`syndrome`、`source` | 新增。`*` 为必填 |

列表返回：

```json
{ "code": 0, "data": { "total": 16, "page": 1, "size": 8, "pages": 2, "items": [ ... ] } }
```

---

## 收藏

| 方法 | 路径 | 参数 | 说明 |
|---|---|---|---|
| POST | `/api/cases/<id>/favorite` | — | 切换收藏。返回 `{"favorited": true/false}` |
| GET | `/api/favorites` | `page`、`size` | 当前用户收藏列表（需登录） |

---

## 批注

| 方法 | 路径 | 参数 | 说明 |
|---|---|---|---|
| GET | `/api/cases/<id>/notes` | — | 该医案的全部批注（公开） |
| POST | `/api/cases/<id>/notes` | JSON：`note`* | 写批注（需登录） |

---

## 检索

| 方法 | 路径 | 参数 | 说明 |
|---|---|---|---|
| POST | `/api/sync` | — | 删索引 → 按 mapping 重建 → 从 **MySQL** 灌入全部医案（库里取不到数据时退回 `cases_seed.json`） |
| GET | `/api/search` | `q`、`dynasty`、`category`、`page`、`size` | 原文全文检索。`q` 与 `dynasty`/`category` 至少给一个；只给筛选时按类浏览该批医案（`match_all` + filter） |

`/api/sync` 返回同步条数与数据源，便于确认台账新增的医案是否已进索引：

```json
{ "code": 0, "message": "同步完成：17 条（数据源 MySQL）",
  "data": { "synced": true, "count": 17, "source": "mysql" } }
```

ES 未连接时返回 `code=1`、HTTP 500，`message` 为「Elasticsearch 未连接，请先启动 ES 再同步」。

`q` 用空格分隔多个词，词之间按 **AND** 处理；`multi_match` 内部也设了 `operator: "and"`，防止"肝郁脾虚"被拆成单字后乱命中。

检索覆盖的字段与权重：

| 字段 | 类型 | 权重 | 说明 |
|---|---|---|---|
| `title` | text (ik_max_word) | 3 | 病名/证名 |
| `physician.text` | text (ik_max_word) | 2 | 医家，搜"张仲景"能命中 |
| `syndrome.text` | text (ik_max_word) | 2 | 证型 |
| `content` | text (ik_max_word) | 1 | 医案原文（课题主检索对象） |
| `source.text` | text (ik_max_word) | 1 | 出处/书名 |
| `category` | keyword | 1 | 直接输"内科"也能命中，不必去点筛选 |
| `dynasty` | keyword | 1 | 同上，输"宋"命中宋代医案 |

`physician` / `syndrome` / `source` 的主字段仍是 `keyword`（筛选、精确匹配用），
另挂一个 `ik_max_word` 分词子字段 `.text` 供检索——`keyword` 本身不分词，不加子字段时搜"仲景"永远 0 条。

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
| GET | `/api/stats/overview` | `{"cases": 16, "physicians": 15, "dynasties": 7}` |
| GET | `/api/stats/dynasty` | `{"dimension": "dynasty", "total": 16, "buckets": [{"name": "明", "count": 4}, ...]}` |
| GET | `/api/stats/category` | 同上，维度为科别 |

---

## 错误码约定

| code | HTTP | 含义 |
|---|---|---|
| 0 | 200 | 成功 |
| 1 | 400 | 参数校验失败 |
| 401 | 400 | 未登录 / 账号密码错误 |
| 404 | 404 | 资源不存在 |
| 503 | 503 | MySQL 连接失败 |
