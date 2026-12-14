# 中医医案文献检索馆

数据库开发技术实训 · 教学 2 班 · 第 3 组

## 课题简介

面向中医医案文献的检索与学习工具。整理历代医案原文，支持按病名、证型、医家、朝代检索与筛选，配合收藏与批注形成个人学习记录，并用统计图表呈现医案文献的分布情况。

## 技术栈

- 后端：Flask（Python）
- 数据库：MySQL
- 检索：Elasticsearch 7.x + IK 中文分词
- 前端：HTML / CSS / JavaScript

## 角色分工

| 成员 | 角色 | 负责内容 |
|---|---|---|
| 闫一凡 | 项目经理 + 产品 + 测试 | 需求拆分、进度跟踪、验收用例、演示脚本 |
| 待定 | 后端开发 | 接口、库表设计、事务处理 |
| 待定 | 检索与前端 | ES 映射与数据同步、检索接口、页面与统计图表 |

## Must 清单

1. **账号**：注册 / 登录，收藏与批注需登录后操作
2. **医案台账**：记录病名、证型、医家、朝代、原文，支持新增与查询
3. **业务记录**：收藏医案、为医案撰写批注
4. **知识检索**：医案原文全文检索（Elasticsearch + ik_max_word）
5. **检索筛选**：按朝代 / 科别过滤结果
6. **数据看板**：按朝代或科别的医案数量统计图，至少 1 个维度
7. **主路径可演示**：登录 → 医案台账 → 收藏批注 → 检索 → 看板，全程跑通

## 启动方式

### 0. 一键启动（推荐）

双击项目根目录的 `start.bat`。脚本按顺序做五件事：

1. 找 Python（找不到会提示，不会一闪而过）
2. 检查 Flask / PyMySQL / elasticsearch 三个包，缺了自动 `pip install -r requirements.txt`
3. 检查 MySQL 3306 是否在监听，没起会提示去 `services.msc` 启动
4. 检查 Elasticsearch 9200，没起就自动拉起 `start-es.bat` 并等到就绪（最多等 80 秒）
5. 启动 Flask 并自动打开浏览器

停止：双击 `stop.bat`，或直接关掉那个黑窗口。ES 要停的话关掉它自己的最小化窗口。

换电脑时只改 `start.bat` 顶部「可修改区」三行：`PY` 改成你本机 python.exe 路径、`ES_HOME` 改成 elasticsearch 解压目录、`APP_PORT` 改端口。

> 本项目是单端口设计，Flask 同时托管 `frontend/`，所以没有单独的前端启动脚本。

### 1. 建库与灌数据

```bash
mysql -u root -p < sql/schema.sql
mysql -u root -p < sql/seed.sql
```

`seed.sql` 末尾自检查询应输出 16 条。

### 2. 生成自己的数据库配置

`backend/config.py` **不在仓库里**（里面有各自的数据库密码），clone 下来后先复制模板：

```bash
cd backend
copy config.example.py config.py      # Windows
cp   config.example.py config.py      # macOS / Linux
```

再把 `config.py` 里的 `TCM_DB_PASSWORD` 默认值改成你本机的 MySQL 密码：

```python
"password": os.getenv("TCM_DB_PASSWORD", "你的密码"),
```

也可以不改文件，直接用环境变量（优先级更高）：

```bash
set TCM_DB_PASSWORD=你的密码
```

> `backend/config.py` 已写进 `.gitignore`，改完不会被提交，也不会覆盖别人的配置。

### 3. 装依赖并启动

```bash
pip install -r requirements.txt
cd backend
python app.py
```

浏览器打开 <http://127.0.0.1:5000/>（馆藏首页），Flask 同时托管 `frontend/`，不用另起静态服务器。
未登录也可浏览与检索；收藏、批注需先登录（右上角「登录 / 注册」）。

### 4. 建检索索引

Elasticsearch 需先单独启动（7.17.x + analysis-ik 插件）。启动后在「知识检索」页点 **重建索引**，或：

```bash
curl -X POST http://127.0.0.1:5000/api/sync
```

返回 `同步完成：16 条` 即成功。ES 没启动时检索会自动走 MySQL LIKE 降级，页面上会标明 `MySQL 降级匹配`。

> **索引结构改过就必须重建一次。** `es_client.py` 的 `INDEX_MAPPING` 里
> `physician` / `syndrome` / `source` 各挂了一个分词子字段 `.text`（用于按医家、证型检索）。
> 老索引没有这个子字段，新代码查它查不到时检索会静默降到 MySQL 模式 —— 表现是页面右上角
> 显示「MySQL 降级匹配」。点一次「重建索引」即可恢复。

### 5. 自检

```bash
curl http://127.0.0.1:5000/api/health
```

`mysql` 与 `elasticsearch` 都应为 `true`。

## 项目结构

```
backend/
  app.py                 路由与统一响应、异常转 JSON
  config.example.py      配置模板（复制成 config.py 后填自己的密码）
  config.py              本机配置，含密码，已被 .gitignore 忽略、不入库
  db.py                  MySQL 访问层（query / query_one / execute）
  es_client.py           ES 客户端、INDEX_MAPPING、bulk 写入
  services/
    auth_service.py      注册、登录（密码哈希）
    case_service.py      医案增查、收藏、批注
    search_service.py    索引同步、原文全文检索与高亮
    stats_service.py     朝代 / 科别统计
  data/cases_seed.json   种子数据（与 sql/seed.sql 保持一致）
frontend/
  index.html            馆藏首页（根路径 / 指向它）
  login.html  cases.html  case_detail.html  search.html  stats.html  favorites.html
  css/antique.css       统一视觉系统：宣纸底 + 赭石主色，按钮/表单/卡片/分页/空态
  css/style.css         旧主题（墨绿），已无页面引用，仅留作对照
  js/common.js          顶栏与页脚注入、请求封装、登录态、分页
sql/
  schema.sql             4 张表 + 索引 + 外键
  seed.sql               16 条种子数据
docs/
  api.md                 接口清单与返回示例
requirements.txt
```

## 接口文档

见 `docs/api.md`。所有接口统一返回 `{code, message, data}`，`code=0` 为成功。

---

数据库开发技术实训 · 2026
