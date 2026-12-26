> **项目 Git 仓库地址**：https://github.com/xuxAkiss/database-lab2

# 基于 PostgreSQL 的“新豆瓣”系统开发项目完成报告

---

## 一、项目目标

本项目旨在模拟真实互联网产品的核心数据建模与原型开发流程，开发一个基于 **PostgreSQL 16** 的简化版类“豆瓣”影视图书评分与兴趣社区系统（“新豆瓣”）。系统以从豆瓣公开榜单真实采集并清洗的 **20 部电影 + 10 本图书**（共 30 部作品、46 个标签、146 名示例用户［含 143 名公开短评用户 + 3 名社区片单策展用户］、160 条真实公开短评及 3 个初始社区片单/书单［15 条推荐语］）作为初始数据集，实现了作品浏览与检索、用户注册登录与个人记录、状态标记（想看/在看/看过）、1～5 星打分与短评管理、高分榜单与 1～5 星分布实时统计，以及片单（豆列）、短评点赞（“有用”）和用户关注动态等全部社区互动功能。

项目全部业务数据、用户会话及统计同步逻辑均严格落库 PostgreSQL，后端使用原生参数化 SQL 充分展现关系型数据库的设计能力与运行可靠性。

---

## 二、系统设计及核心 API 说明

### 2.1 整体架构设计

```mermaid
flowchart LR
    UI["极简原生前端 (HTML/CSS/JS)<br/>http://127.0.0.1:8000"] -->|Fetch REST JSON| API["FastAPI 后端服务<br/>(uvicorn + Pydantic v2)"]
    API -->|psycopg3 连接池<br/>原生参数化 SQL| PG["PostgreSQL 16 (Docker)<br/>11 张业务表 + pg_trgm 索引<br/>PL/pgSQL 触发器 + 视图"]
    Scripts["Python 数据管道<br/>crawl_douban → clean_data → import_data"] -->|幂等事务写入| PG
```

- **数据层（PostgreSQL 16）**：通过 [docker-compose.yml](../docker-compose.yml) 容器化部署（映射 `127.0.0.1:5433`），启动即自动执行 [db/schema.sql](../db/schema.sql) 完成扩展、表结构、约束、索引、触发器与视图初始化。
- **数据采集与入库层**：[crawl_douban.py](../scripts/crawl_douban.py)（礼貌限速与本地缓存）→ [clean_data.py](../scripts/clean_data.py)（清洗去重并输出 JSON 与幂等 SQL）→ [import_data.py](../scripts/import_data.py)（事务幂等入库与一致性自检）。
- **后端服务层**：基于 FastAPI + `psycopg` v3 连接池（无重型 ORM 遮蔽 SQL），将 PostgreSQL 原生约束错误码（`23505`、`23514`、`23503`）精准映射为 HTTP `409` / `400` / `404`。
- **极简前端层**：[frontend/index.html](../frontend/index.html) 零构建单页应用，覆盖作品检索、高分榜单、详情互动弹窗、片单管理、关注动态与我的主页 5 大模块。

### 2.2 核心 API 接口清单

| 模块 | 方法与路径 | 功能说明 | 鉴权要求 |
| :--- | :--- | :--- | :---: |
| **系统状态** | `GET /api/health` | 验证数据库连接与 PostgreSQL 版本 | 否 |
| **账号与主页** | `POST /api/auth/register` | 用户注册（唯一用户名检查）并签发会话令牌 | 否 |
| | `POST /api/auth/login` | 用户登录（`scrypt` 校验 + 写入 `user_sessions`） | 否 |
| | `POST /api/auth/logout` | 服务端删除会话记录，实现真退出登录 | 是 |
| | `GET /api/users/me/profile` | 查看我的标记、我的短评、我的片单与关注统计 | 是 |
| | `GET /api/users` | 浏览社区用户与关注状态 | 可选 |
| **作品与检索** | `GET /api/tags` | 获取全部有效标签及关联作品数量 | 否 |
| | `GET /api/works` | 关键词模糊检索（`q`）、标签筛选（`tag`）、品类过滤（`work_type`）与排序 | 否 |
| | `GET /api/works/leaderboard` | 查询 `v_work_leaderboard` 高分榜单与 1～5 星分布 | 否 |
| | `GET /api/works/{work_id}` | 作品详情、标签、实时均分/人数、1～5 星分布及全部短评 | 可选 |
| **状态与评评** | `PUT /api/works/{work_id}/status` | 标记/更新作品状态（`wish` / `doing` / `done`） | 是 |
| | `POST /api/works/{work_id}/reviews` | 发表 1～5 星评分与短评（重复打分返回 409） | 是 |
| | `PUT /api/reviews/{review_id}` | 修改本人发表的评分与短评（非本人返回 403） | 是 |
| | `DELETE /api/reviews/{review_id}` | 删除本人发表的短评并同步更新作品统计 | 是 |
| **社区互动** | `POST / DELETE /api/reviews/{review_id}/like` | 对他人短评点赞（“有用”）或取消点赞（禁止自赞/重复点赞） | 是 |
| | `POST / GET / DELETE /api/doulists...` | 创建、浏览、删除片单/书单，增删作品条目并写推荐语 | 写操作需登录 |
| | `POST / DELETE /api/users/{id}/follow` | 关注或取消关注用户（数据库层禁止关注自己/重复关注） | 是 |
| | `GET /api/users/{id}/following` & `followers` | 查看关注列表与粉丝列表 | 否 |
| | `GET /api/feed` | 查看所关注用户的最新评分与短评动态 | 是 |

---

## 三、PostgreSQL 设计要点总结

详细 ER 图、全部 11 张表字段字典及 `EXPLAIN ANALYZE` 报告见独立文档 [docs/database_design.md](database_design.md)。核心设计要点归纳如下：

1. **规范化拆表与业务解耦**
   - 设计 **11 张核心表**（`users`、`user_sessions`、`works`、`tags`、`work_tags`、`user_work_status`、`reviews`、`review_likes`、`doulists`、`doulist_items`、`user_follows`），严格满足 3NF；
   - 将 **观影/阅读状态（`user_work_status`）** 与 **评分短评（`reviews`）** 独立拆表，使“想看”无需打分、删除短评不丢失观影状态，确保 `reviews.rating` 可严格设置 `NOT NULL CHECK (rating BETWEEN 1 AND 5)`；
   - 统一抽象 `works` 承载电影与图书，共性字段关系化建模，差异化属性通过 `metadata JSONB` 扩展；将豆瓣站外十分制总分保留在 `douban_rating`，本站评分体系 100% 由 `reviews` 驱动，保证榜单、均分、人数与星级分布绝对自洽。
2. **完备的数据完整性约束**
   - 借助复合主键防重（`work_tags`、`user_work_status`、`review_likes`、`doulist_items`、`user_follows`）；
   - 通过 `UNIQUE (user_id, work_id)` 防止同一用户对同一作品重复刷分，`UNIQUE (username)` 防止重名注册；
   - 通过 `CHECK (follower_id <> followee_id)` 从数据库层杜绝关注自己，`CHECK (rating BETWEEN 1 AND 5)`、`CHECK (status IN ('wish','doing','done'))` 及非空修剪长度约束兜底数据合法性；
   - 全部外键配置 `ON DELETE CASCADE`，保障删库/注销时的引用完整性。
3. **面向查询场景的索引与视图优化**
   - 启用 `pg_trgm` 扩展建立 `idx_works_title_trgm`、`idx_works_creator_trgm` GIN 索引，解决 `ILIKE '%关键词%'` 无法走普通 B-tree 的痛点；
   - 建立榜单免排序复合索引 `idx_works_leaderboard (avg_rating DESC, rating_count DESC, id ASC)`、标签反查索引 `idx_work_tags_tag_work`、星级分布索引 `idx_reviews_work_rating` 等共 19 个索引，并经 `EXPLAIN (ANALYZE, BUFFERS)` 实测全部命中预期索引计划；
   - 提供视图 `v_work_rating_distribution`（单次扫描输出 1～5 星分布）与 `v_work_leaderboard`（窗口函数 `RANK()` 计算总榜与分类榜排名）。
4. **统计强一致同步机制**
   - 在 `works` 表中维护整型 `rating_count` 与 `rating_sum`，将 `avg_rating` 定义为 **PostgreSQL 存储生成列（`GENERATED ALWAYS AS ... STORED`）**，消除浮点累加漂移；
   - 配合 PL/pgSQL 触发器 `trg_reviews_sync_work_stats`（监听 `INSERT / UPDATE / DELETE`）与 `trg_reviews_truncate_reset` 原子增减计数与总分；同理通过 `trg_review_likes_sync_count` 自动同步 `reviews.like_count`。

---

## 四、AI 使用过程（日志与总结）

完整的真实协作记录见 [docs/ai_usage_log.md](ai_usage_log.md)，这里附上精简版日志与总结：

### 4.1 真实 AI 使用日志简表

| 阶段 | 工具 | 实际 Prompt / 操作 | AI 产出 | 是否修改及修改内容 |
| :--- | :--- | :--- | :--- | :--- |
| 方案规划 | Antigravity (Gemini) | `查看实验要求，给一个满分企划`；`电影 + 图书吧，可以用docker，只不过我还怎么没用过` | 11 张表设计思路、前后端技术选型与 Docker 新手引导 | 是：确定“电影 + 图书”双品类；把年份下限从 `1888` 放宽至 `1..2100`；分开存豆瓣参考分与本站均分 |
| 搭环境与抓取 | Antigravity (Gemini) | 本地启动 Docker Desktop、切换直连后回复 `好了`；遇验证后填个人 Cookie 至 `.env` 回复 `方案A填好了` | 完整项目骨架、PG 16 容器及 30 部作品原始数据 | 是：补上遗漏的 `load_dotenv()`；按 `<br>` 重写图书 `#info` 解析并兼容 `出版时间`；改从 `criteria` 提取图书标签 |
| 清洗测试与排错 | Antigravity (Gemini) | 让 AI 完成清洗、入库、全量测试与索引验证 | `cleaned_works.json` / `seed_data.sql`、`pytest` 12 项全通过、执行计划 | 是：避开本机 PG 14 占用的 `5432` 端口改用 `5433`；用 `python -m pip` 装依赖；用 `docker cp` + `psql -f` 解决管道中文乱码 |
| 体验反馈与交互完善 | Antigravity (Gemini) | `1、查看其他用户创建的列表及其中的作品似乎没能做到。2、关注和粉丝列表应该在点击我的主页后，点击关注和粉丝两个位置，再出现可滑动式的列表`；随后反馈按钮无反应且仍显示旧版平铺列表 | 补充 3 个示例社区片单/书单、后端返回 `doulist_count` 与 `is_following`、前端新增用户主页弹窗与可滑动关注/粉丝弹窗；排查出浏览器缓存了旧版 `app.js`/`style.css` | 是：片单页增加“全部 / 其他用户 / 我创建的”筛选；我的主页关注/粉丝改为点击弹窗滑动浏览并支持关注/取关/回关；给静态资源加 `?v=20261226` 与 `Cache-Control: no-store` |

### 4.2 AI 使用总结

- **AI 帮了什么**：我之前没怎么用过 Docker，也不熟全栈联调，AI 帮我完成了大部分代码编写（建表脚本、Docker 配置、爬虫/清洗脚本、FastAPI 接口、极简前端、测试用例）以及报错排查。
- **AI 做错了什么**：初版图书爬虫假设了错误的标签选择器（导致 10 本书标签为 0、作者全变“佚名”），且漏了 `load_dotenv()`；初版 `release_year` 下限设为 `1888` 没兼顾早期图书；Docker 默认映射 `5432` 没考虑到我电脑原本已有 PG 14 服务。
- **自己改了什么 / 亲自做了什么**：拍板“电影 + 图书”和 Docker 方案；亲手启动 Docker Desktop、切网络直连、用自己浏览器获取 Cookie 填入本地 `.env`（不提交 Git）；对照任务书逐项核查交付物与测试结果。
- **自己把关并理解了什么**：重点理解并确认了核心数据库设计——为什么把标签拆成 `tags`/`work_tags`、为什么把观影状态和打分短评拆成两张表、为什么分开存豆瓣评分与本站实时分、各约束如何防刷分/自关/重复点赞，以及触发器 + 生成列如何保证均分和点赞数自动同步。

---

## 五、测试结果

完整 26 项测试用例（步骤、输入、预期输出、实际结果）见 [docs/test_cases.md](test_cases.md)。

1. **示例数据清洗与幂等入库验证**：
   - `clean_data.py` 输出：`movies=20`、`books=10`、`total_tags=46`、`seed_users=143`、`total_reviews=160`（0 条无效丢弃）；`import_data.py` 另幂等内置 3 名社区策展用户（`seed_users` 共 146 名）与 3 个初始社区片单/书单（共 15 条推荐语）。
   - 连续两次运行 `import_data.py`：二次运行新增短评 `0` 条、新增片单 `0` 个（100% 幂等），两次均通过全表作品的 `rating_count / rating_sum / avg_rating` 与 `reviews` 聚合一致性断言。
2. **自动化测试结果（`pytest -v`）**：
   - **12 项测试全部通过（`12 passed in 1.36s`）**，包括 7 项 PostgreSQL 约束/触发器直测与 5 组涵盖 7 大类业务需求的端到端 API 测试（含重复打分 409、非法分值拦截、越权修改 403、重复点赞 409、禁止关注自己 400、禁止重复关注 409、片单 CRUD、统计实时更新与关注动态）。
3. **执行计划与在线接口探针**：
   - `EXPLAIN (ANALYZE, BUFFERS)` 实测：三元组搜索 `0.258 ms`、标签联查 `0.142 ms`、高分榜单免排序扫描 `0.170 ms`、星级分布聚合 `0.064 ms`；
   - 启动 `uvicorn` 后实测 `/api/health`、`/`、`/api/works`、`/api/works/leaderboard`、`/api/tags`、`/docs` 全部返回 `200 OK`。
4. **核心功能运行截图展示**：

![图 1：作品详情、状态标记、短评编辑与“有用”点赞互动](screenshots/fig1_work_detail_like.jpg)
*图 1：作品详情弹窗——支持“想看/在看/看过”状态标记、加入自建片单、1～5 星打分与短评编辑，以及对他人的短评点赞（触发器自动维护点赞总数）。*

![图 2：评分统计实时同步与星级分布](screenshots/fig2_rating_sync.jpg)
*图 2：评分统计实时同步——对《霸王别姬》新增 1 条 1 星短评后，本站均分立即由 `5.00` 更新为 `4.33`（6 人评分），1～5 星分布条与背景高分榜单排名实时联动刷新。*

![图 3：片单/书单管理与浏览其他用户创建的列表](screenshots/fig3_doulists_community.jpg)
*图 3：片单 / 书单页面——支持“全部 / 其他用户 / 我创建的”筛选切换，可直接浏览其他用户（如“跨媒介漫游者”）创建的影书联动片单及其收录作品与推荐语。*

![图 4：我的主页与可滑动的关注/粉丝列表弹窗](screenshots/fig4_profile_follow_modal.png)
*图 4：我的主页与可滑动关注/粉丝弹窗——点击个人主页顶部的“关注 / 粉丝”统计按钮弹出可滚动列表，支持弹窗内切换标签页并直接关注或取消关注。*

![图 5：社区用户发现与关注动态流](screenshots/fig5_community_feed.jpg)
*图 5：社区与动态页面——右侧浏览社区用户并执行关注（`+ 关注` / `已关注（取关）`），左侧实时汇总所关注用户的最新评分与短评动态。*

---

## 六、遇到的问题及如何解决

| 遇到的问题 | 原因分析 | 解决方法（含 AI 协助排查） |
| :--- | :--- | :--- |
| **1. 直连豆瓣出现 TLS 超时与 `sec.douban.com` 跳转** | 代理线路影响直连握手；未登录访问单部详情页会触发安全验证跳转 | 爬虫触发验证立即停止、不做绕过；我手动切回国内直连并从浏览器取出自己的登录态 Cookie 写入 `.env`（已加入 `.gitignore`）后顺利限速抓完 |
| **2. 图书 Top250 详情页作者全为“佚名”且标签为 0** | 图书页 `#info` 中 `<span class="pl"> 作者</span>:` 与 `<a>` 之间有换行导致按行切分失败；标签数据位于页面脚本变量 `criteria` 而非 `#db-tags-section` | 借助 AI 查看 `data/raw_cache/` 里的缓存网页定位原因后，改成按 `<br>` 分段解析 `#info`、兼容 `出版时间` 并补充从 `criteria` 提取读者标签，直接重读本地缓存修复 |
| **3. 连接 Docker PG 时报错 `用户 "douban" Password 认证失败`** | 通过 `netstat` 与 `Get-Service` 查出电脑本机原有 `postgresql-x64-14` 服务占用了 `5432` 端口，抢占了回环连接 | 让 AI 将 `docker-compose.yml` 容器映射端口改为 `127.0.0.1:5433:5432`，同步更新 `.env` 和默认配置，避开本机 PG 14 |
| **4. Windows 下运行 `pip.exe` 报错 & PowerShell 管道中文乱码** | 当前 Windows 环境下直接调 `pip.exe` 触发系统 DLL 报错；PowerShell 5.1 管道向 `docker exec -i psql` 传递 UTF-8 中文会乱码 | 安装依赖改用 `.venv\Scripts\python.exe -m pip`；执行含中文的 SQL 文件改为 `docker cp` 拷进容器后再用 `psql -f` 执行 |
