# 新豆瓣（New Douban）—— 基于 PostgreSQL 16 的影视图书评分与兴趣社区系统

本项目是一个基于 **PostgreSQL 16 + FastAPI + 原生前端** 开发的简化版类“豆瓣”影视图书评分与兴趣社区系统。系统以豆瓣电影 Top250（20 部）与图书 Top250（10 部）公开数据为初始样本（共 30 部作品、46 个标签、146 名示例用户［含 143 名公开短评用户 + 3 名社区片单策展用户］、160 条真实公开短评、3 个初始社区片单/书单［15 条推荐语］），所有业务数据、用户会话、状态标记、评分统计与社区互动关系均完整存储在 PostgreSQL 数据库中。

---

## 一、核心功能特性

- **作品浏览与检索**：支持电影/图书双品类切换、基于 `pg_trgm` GIN 三元组索引的作品名/导演/作者模糊搜索、按标签筛选及多维度排序（均分/热度/年份）。
- **状态标记与评分短评**：支持“想看/想读（`wish`）”、“在看/在读（`doing`）”、“看过/读过（`done`）”状态标记，支持 1～5 星整数评分与短评发表、修改、删除。
- **数据库层强一致性统计**：通过 PostgreSQL **PL/pgSQL 触发器 + `GENERATED ALWAYS AS ... STORED` 存储生成列** 自动同步作品平均分、评分人数及短评点赞数；通过数据库视图实时输出高分榜单与 1～5 星分布。
- **社区互动闭环**：
  - **片单 / 书单（豆列）**：创建自定义列表、收录多部作品并填写推荐语、移出作品、删除列表、查看他人列表。
  - **短评点赞**：对其他用户的短评点赞（“有用”）或取消点赞，禁止重复点赞及给自己点赞。
  - **用户关注与动态**：关注/取关用户、查看关注列表与粉丝列表、浏览所关注用户的最新评分短评动态，数据库约束禁止关注自己与重复关注。

---

## 二、目录结构

```text
work2/
├── docker-compose.yml          # Docker Compose 启动 PostgreSQL 16（映射至 127.0.0.1:5433）
├── requirements.txt            # Python 依赖清单
├── .env.example                # 环境变量配置模板
├── README.md                   # 项目配置与本地运行指南
├── db/
│   └── schema.sql              # PostgreSQL 建表、约束、索引、触发器与视图脚本
├── scripts/
│   ├── crawl_douban.py         # 豆瓣公开数据礼貌爬虫（含本地 HTML 缓存与防爬检测）
│   ├── clean_data.py           # 数据清洗脚本（输出 JSON 与幂等 SQL）
│   └── import_data.py          # 幂等入库与触发器统计一致性校验脚本
├── data/
│   ├── raw_works.json          # 原始抓取结果（30 部作品）
│   ├── cleaned_works.json      # 清洗后示例数据（JSON）
│   └── seed_data.sql           # 清洗后示例数据（可直接在 PG 执行的幂等 SQL）
├── backend/
│   ├── config.py               # 配置加载
│   ├── db.py                   # psycopg3 连接池与 PostgreSQL 错误码映射
│   ├── security.py             # scrypt 密码加盐哈希与会话令牌生成
│   ├── deps.py                 # Bearer Token 会话鉴权
│   ├── schemas.py              # Pydantic 请求校验模型
│   ├── main.py                 # FastAPI 入口与静态页面托管
│   └── routers/
│       ├── auth.py             # 注册、登录、登出、个人中心与用户列表
│       ├── works.py            # 作品检索、标签、高分榜单、详情与状态标记
│       ├── reviews.py          # 评分短评增删改与点赞/取消点赞
│       └── community.py        # 片单/书单管理、用户关注与关注动态流
├── frontend/                   # 零构建极简原生 HTML/CSS/JS 前端演示页
│   ├── index.html
│   ├── style.css
│   └── app.js
├── tests/
│   ├── conftest.py             # Pytest 测试夹具（测试后自动清理 utest_% 记录）
│   ├── test_db_constraints.py  # 数据库约束与触发器直测（7 项）
│   ├── test_api.py             # 7 大类业务与接口端到端测试（5 组）
│   └── explain_analyze.sql     # 索引与查询执行计划验证脚本
└── docs/
    ├── database_design.md      # 独立数据库设计文档（ER图/表结构/4大问题/EXPLAIN）
    ├── test_cases.md           # 详细测试用例与实测结果记录
    ├── ai_usage_log.md         # 真实 AI 使用日志与反思总结
    └── project_report.md       # 项目完成报告（水杉提交版）
```

---

## 三、本地运行指南（含 Docker 新手步骤）

### 第 1 步：启动 Docker Desktop 并初始化 PostgreSQL 16

> **说明**：本项目默认将容器内的 PostgreSQL `5432` 端口映射到宿主机的 `127.0.0.1:5433`，以避免与 Windows 本机可能已安装的 PostgreSQL 服务（占用 `5432` 端口）产生端口冲突。

1. 在 Windows 开始菜单搜索并打开 **Docker Desktop**（首次打开可点击 **Continue without signing in / Skip** 跳过登录），等待左下角状态栏显示绿色 **Engine running**。
2. 在项目根目录 `work2/` 下打开终端，执行以下命令启动数据库（首次运行会自动拉取 `postgres:16-alpine` 镜像并自动执行 [db/schema.sql](db/schema.sql) 完成建表、索引、触发器与视图初始化）：

```powershell
docker compose up -d
```

3. 确认数据库健康状态及已建表结构：

```powershell
docker exec newdouban-pg pg_isready -U douban -d newdouban
docker exec newdouban-pg psql -U douban -d newdouban -c "\dt" -c "\dv"
```

---

### 第 2 步：准备 Python 环境与配置

1. 创建并启用虚拟环境，安装项目依赖（Windows 下推荐使用 `python -m pip`）：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

2. 复制环境变量模板 `.env.example` 为 `.env`：

```powershell
Copy-Item .env.example .env
```

默认配置如下：

```ini
DATABASE_URL=postgresql://douban:douban_pass@127.0.0.1:5433/newdouban
APP_HOST=127.0.0.1
APP_PORT=8000
SESSION_TTL_DAYS=7
```

---

### 第 3 步：导入清洗后的示例数据（两种方式任选其一）

仓库的 `data/` 目录已经包含清洗完毕的 [cleaned_works.json](data/cleaned_works.json) 与 [seed_data.sql](data/seed_data.sql)。

- **方式 A（推荐）：运行幂等入库与一致性校验脚本**

```powershell
.\.venv\Scripts\python.exe scripts\import_data.py
```

脚本会自动以事务方式幂等写入 30 部作品、46 个标签、146 名示例用户（含 143 名短评用户 + 3 名社区策展用户）、160 条短评以及 3 个初始社区片单/书单（共 15 条推荐语），并在提交后自动核验所有作品的 `rating_count`、`rating_sum`、`avg_rating` 与 `reviews` 表实时聚合完全一致。

- **方式 B：直接通过 `psql` 导入纯 SQL 数据脚本**（Windows 下建议复制进容器执行以保证 UTF-8 编码无损）

```powershell
docker cp data\seed_data.sql newdouban-pg:/tmp/seed_data.sql
docker exec newdouban-pg psql -U douban -d newdouban -f /tmp/seed_data.sql
```

*(可选) 若需重新抓取与清洗豆瓣最新公开数据*：如遇到未登录详情页跳转人机验证，可在 `.env` 中临时配置本人浏览器的 `DOUBAN_COOKIE` 后执行：

```powershell
.\.venv\Scripts\python.exe scripts\crawl_douban.py --movies 20 --books 10
.\.venv\Scripts\python.exe scripts\clean_data.py
.\.venv\Scripts\python.exe scripts\import_data.py
```

---

### 第 4 步：启动后端与极简演示页面

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
```

启动后在浏览器访问：
- **极简前端演示页面**：http://127.0.0.1:8000
- **交互式 API 文档（Swagger UI）**：http://127.0.0.1:8000/docs
- **健康检查接口**：http://127.0.0.1:8000/api/health

---

## 四、运行测试与数据库调优检查

1. **运行全量自动化测试**（涵盖 PostgreSQL 约束直测 + 7 大类业务 API 测试，测试结束后会自动清理 `utest_%` 测试账号数据，保留示例数据完整）：

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

2. **验证索引与执行计划（EXPLAIN ANALYZE）**：

```powershell
docker cp tests\explain_analyze.sql newdouban-pg:/tmp/explain_analyze.sql
docker exec newdouban-pg psql -U douban -d newdouban -f /tmp/explain_analyze.sql
```

---

## 五、常用 Docker 运维命令速查

| 目的 | 命令 |
| :--- | :--- |
| 启动数据库（后台运行） | `docker compose up -d` |
| 查看容器运行状态 | `docker compose ps` |
| 进入交互式 `psql` 命令行 | `docker exec -it newdouban-pg psql -U douban -d newdouban` |
| 停止容器（保留数据卷） | `docker compose down` |
| **清空数据库并重建**（重置演示环境） | `docker compose down -v` 后再运行 `docker compose up -d` |

> **注意**：如果你本机原先安装过 PostgreSQL 并希望直接使用本机 PG 而非 Docker，只需手动在本地数据库创建 `newdouban` 库执行 [db/schema.sql](db/schema.sql)，并修改 `.env` 中的 `DATABASE_URL` 端口与账号即可。
