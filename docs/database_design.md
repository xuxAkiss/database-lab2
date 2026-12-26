# 新豆瓣（New Douban）PostgreSQL 数据库设计文档

> 本文档对应项目需求中的核心考察模块（55 分），完整阐述“新豆瓣”影视图书评分与兴趣社区系统的业务实体建模、E-R 关系图、11 张表结构定义、设计思路与拆表依据、约束与索引体系，以及基于触发器与存储生成列的评分统计同步机制。

---

## 一、业务实体与需求分析

围绕“影视图书浏览检索 → 状态标记与打分短评 → 榜单与星级分布统计 → 片单/点赞/关注社交”的业务闭环，系统提炼出以下核心实体与关系：

1. **用户（`users`）与登录会话（`user_sessions`）**
   - 注册用户拥有全局唯一的 `username`、加盐 `scrypt` 密码哈希、昵称、签名与注册时间；
   - 通过 `is_seed` 区分“豆瓣公开示例短评同步用户（仅展示，禁止登录）”与“本系统自主注册用户”；
   - 登录令牌持久化存储在 `user_sessions` 表中，支持服务端显式退出登录与过期控制。
2. **作品（`works`）与标签（`tags` / `work_tags`）**
   - 统一建模电影（`movie`）与图书（`book`）等多品类作品，共用名称、原名、发行年份、导演/作者（`creator`）、简介、封面等核心字段，并通过 `JSONB` 字段 `metadata` 灵活承载异构属性（电影的片长/制片国家/主演，图书的出版社/页数/ISBN/译者）；
   - 一部作品可拥有多个标签，一个标签可对应多部作品，属于典型多对多（M:N）关系。
3. **观影/阅读状态（`user_work_status`）与评分短评（`reviews`）**
   - 用户对作品的状态标记（`wish` 想看/想读、`doing` 在看/在读、`done` 看过/读过）与打分短评相互独立；
   - 同一用户对同一作品只能发表一条 1～5 星的评分记录（可修改或删除），杜绝重复刷分。
4. **社区互动实体**
   - **短评点赞（`review_likes`）**：用户与短评之间的 M:N 关系，保证同一用户对同一条短评只能点赞一次；
   - **片单/书单（`doulists`）与收录条目（`doulist_items`）**：用户可创建多个列表，列表与作品为携带“推荐语（`recommendation`）”属性的 M:N 关系；
   - **用户关注（`user_follows`）**：用户与用户之间的自关联 M:N 关系，禁止重复关注与关注自己。

---

## 二、完整的表关系图（E-R 图）

```mermaid
erDiagram
    users ||--o{ user_sessions : "拥有会话 (1:N)"
    users ||--o{ user_work_status : "标记状态 (1:N)"
    users ||--o{ reviews : "发表短评 (1:N)"
    users ||--o{ review_likes : "点赞短评 (1:N)"
    users ||--o{ doulists : "创建豆列 (1:N)"
    users ||--o{ user_follows : "关注者 follower (1:N)"
    users ||--o{ user_follows : "被关注者 followee (1:N)"

    works ||--o{ work_tags : "关联标签 (1:N)"
    tags  ||--o{ work_tags : "归类作品 (1:N)"
    works ||--o{ user_work_status : "被标记状态 (1:N)"
    works ||--o{ reviews : "获得短评 (1:N)"
    works ||--o{ doulist_items : "被收录入单 (1:N)"

    reviews ||--o{ review_likes : "收到点赞 (1:N)"
    doulists ||--o{ doulist_items : "包含条目 (1:N)"
```

---

## 三、详细表结构说明（共 11 张表 + 2 个视图）

完整建表脚本见 [db/schema.sql](../db/schema.sql)。

### 3.1 `users`（用户表）

| 字段名 | 数据类型 | 主/外键 | 是否必填 | 约束 | 字段含义 |
| :--- | :--- | :--- | :---: | :--- | :--- |
| `id` | `BIGSERIAL` | **PK** | 是 | 自增主键 | 用户唯一 ID |
| `username` | `VARCHAR(50)` | — | 是 | `UNIQUE`, `CHECK (char_length(trim(username)) >= 2)` | 登录用户名（唯一） |
| `password_hash` | `VARCHAR(255)` | — | 是 | `NOT NULL` | `scrypt` 加盐密码哈希 |
| `nickname` | `VARCHAR(50)` | — | 是 | `CHECK (char_length(trim(nickname)) >= 1)` | 社区展示昵称 |
| `bio` | `TEXT` | — | 是 | `DEFAULT ''` | 个人签名/简介 |
| `is_seed` | `BOOLEAN` | — | 是 | `DEFAULT FALSE` | 是否为初始爬虫导入的示例用户 |
| `created_at` | `TIMESTAMPTZ` | — | 是 | `DEFAULT NOW()` | 注册时间 |

### 3.2 `user_sessions`（登录会话表）

| 字段名 | 数据类型 | 主/外键 | 是否必填 | 约束 | 字段含义 |
| :--- | :--- | :--- | :---: | :--- | :--- |
| `token` | `VARCHAR(128)` | **PK** | 是 | 主键 | 随机 Bearer 会话令牌 |
| `user_id` | `BIGINT` | **FK** → `users(id)` | 是 | `ON DELETE CASCADE` | 所属用户 ID |
| `created_at` | `TIMESTAMPTZ` | — | 是 | `DEFAULT NOW()` | 会话签发时间 |
| `expires_at` | `TIMESTAMPTZ` | — | 是 | `CHECK (expires_at > created_at)` | 会话过期时间 |

### 3.3 `works`（作品表）

| 字段名 | 数据类型 | 主/外键 | 是否必填 | 约束 | 字段含义 |
| :--- | :--- | :--- | :---: | :--- | :--- |
| `id` | `BIGSERIAL` | **PK** | 是 | 自增主键 | 作品唯一 ID |
| `douban_id` | `VARCHAR(32)` | — | 否 | `UNIQUE (work_type, douban_id)` | 豆瓣原始 Subject ID（幂等去重） |
| `work_type` | `VARCHAR(16)` | — | 是 | `CHECK (work_type IN ('movie','book','music'))` | 作品品类（默认 `'movie'`） |
| `title` | `VARCHAR(200)` | — | 是 | `CHECK (char_length(trim(title)) >= 1)` | 作品中文名/主标题 |
| `original_title` | `VARCHAR(200)` | — | 是 | `DEFAULT ''` | 原名/副标题 |
| `release_year` | `SMALLINT` | — | 否 | `CHECK (release_year IS NULL OR release_year BETWEEN 1 AND 2100)` | 发行/出版年份 |
| `release_date` | `VARCHAR(32)` | — | 是 | `DEFAULT ''` | 完整发行/出版日期文本 |
| `creator` | `VARCHAR(200)` | — | 是 | `CHECK (char_length(trim(creator)) >= 1)` | 导演（电影）或作者（图书） |
| `summary` | `TEXT` | — | 是 | `DEFAULT ''` | 作品简介 |
| `cover_url` | `TEXT` | — | 是 | `DEFAULT ''` | 封面图片地址 |
| `douban_rating` | `NUMERIC(3,1)` | — | 否 | `CHECK (douban_rating BETWEEN 0.0 AND 10.0)` | 豆瓣站外原始参考分（0~10） |
| `metadata` | `JSONB` | — | 是 | `DEFAULT '{}'::jsonb` | 扩展属性（片长/国家/主演或出版社/页数/ISBN） |
| `rating_count` | `INTEGER` | — | 是 | `DEFAULT 0`, `CHECK (rating_count >= 0)` | 冗余统计：本站总评分人数 |
| `rating_sum` | `INTEGER` | — | 是 | `DEFAULT 0`, `CHECK (rating_sum >= 0)` | 冗余统计：本站评分星级总和 |
| `avg_rating` | `NUMERIC(3,2)` | — | — | `GENERATED ALWAYS AS (...) STORED` | **存储生成列**：本站实时均分（保留 2 位小数） |
| `created_at` | `TIMESTAMPTZ` | — | 是 | `DEFAULT NOW()` | 入库时间 |
| `updated_at` | `TIMESTAMPTZ` | — | 是 | `DEFAULT NOW()` | 最近更新时间（由触发器维护） |

### 3.4 `tags`（标签字典表）

| 字段名 | 数据类型 | 主/外键 | 是否必填 | 约束 | 字段含义 |
| :--- | :--- | :--- | :---: | :--- | :--- |
| `id` | `SERIAL` | **PK** | 是 | 自增主键 | 标签 ID |
| `name` | `VARCHAR(50)` | — | 是 | `UNIQUE`, `CHECK (char_length(trim(name)) >= 1)` | 规范化标签名称（如“剧情”“科幻”） |
| `created_at` | `TIMESTAMPTZ` | — | 是 | `DEFAULT NOW()` | 创建时间 |

### 3.5 `work_tags`（作品-标签关联表，M:N）

| 字段名 | 数据类型 | 主/外键 | 是否必填 | 约束 | 字段含义 |
| :--- | :--- | :--- | :---: | :--- | :--- |
| `work_id` | `BIGINT` | **PK, FK** → `works(id)` | 是 | `ON DELETE CASCADE` | 作品 ID |
| `tag_id` | `INTEGER` | **PK, FK** → `tags(id)` | 是 | `ON DELETE CASCADE` | 标签 ID |

### 3.6 `user_work_status`（用户标记状态表，M:N）

| 字段名 | 数据类型 | 主/外键 | 是否必填 | 约束 | 字段含义 |
| :--- | :--- | :--- | :---: | :--- | :--- |
| `user_id` | `BIGINT` | **PK, FK** → `users(id)` | 是 | `ON DELETE CASCADE` | 用户 ID |
| `work_id` | `BIGINT` | **PK, FK** → `works(id)` | 是 | `ON DELETE CASCADE` | 作品 ID |
| `status` | `VARCHAR(16)` | — | 是 | `CHECK (status IN ('wish','doing','done'))` | 标记状态（想看/在看/看过） |
| `updated_at` | `TIMESTAMPTZ` | — | 是 | `DEFAULT NOW()` | 更新时间 |

### 3.7 `reviews`（评分与短评表）

| 字段名 | 数据类型 | 主/外键 | 是否必填 | 约束 | 字段含义 |
| :--- | :--- | :--- | :---: | :--- | :--- |
| `id` | `BIGSERIAL` | **PK** | 是 | 自增主键 | 短评 ID（便于被点赞引用） |
| `user_id` | `BIGINT` | **FK** → `users(id)` | 是 | `ON DELETE CASCADE`, `UNIQUE (user_id, work_id)` | 评价用户 ID |
| `work_id` | `BIGINT` | **FK** → `works(id)` | 是 | `ON DELETE CASCADE`, `UNIQUE (user_id, work_id)` | 被评价作品 ID |
| `rating` | `SMALLINT` | — | 是 | `CHECK (rating BETWEEN 1 AND 5)` | 1～5 星整数评分 |
| `content` | `TEXT` | — | 是 | `DEFAULT ''`, `CHECK (char_length(content) <= 2000)` | 短评正文 |
| `like_count` | `INTEGER` | — | 是 | `DEFAULT 0`, `CHECK (like_count >= 0)` | 冗余统计：被点赞（“有用”）总数 |
| `created_at` | `TIMESTAMPTZ` | — | 是 | `DEFAULT NOW()` | 发表时间 |
| `updated_at` | `TIMESTAMPTZ` | — | 是 | `DEFAULT NOW()` | 修改时间 |

### 3.8 `review_likes`（短评点赞表，M:N）

| 字段名 | 数据类型 | 主/外键 | 是否必填 | 约束 | 字段含义 |
| :--- | :--- | :--- | :---: | :--- | :--- |
| `user_id` | `BIGINT` | **PK, FK** → `users(id)` | 是 | `ON DELETE CASCADE` | 点赞用户 ID |
| `review_id` | `BIGINT` | **PK, FK** → `reviews(id)` | 是 | `ON DELETE CASCADE` | 被点赞短评 ID |
| `created_at` | `TIMESTAMPTZ` | — | 是 | `DEFAULT NOW()` | 点赞时间 |

### 3.9 `doulists`（片单/书单表）

| 字段名 | 数据类型 | 主/外键 | 是否必填 | 约束 | 字段含义 |
| :--- | :--- | :--- | :---: | :--- | :--- |
| `id` | `BIGSERIAL` | **PK** | 是 | 自增主键 | 片单/书单 ID |
| `user_id` | `BIGINT` | **FK** → `users(id)` | 是 | `ON DELETE CASCADE` | 创建者用户 ID |
| `title` | `VARCHAR(100)` | — | 是 | `CHECK (char_length(trim(title)) >= 1)` | 列表名称 |
| `description` | `TEXT` | — | 是 | `DEFAULT ''` | 列表简介 |
| `created_at` | `TIMESTAMPTZ` | — | 是 | `DEFAULT NOW()` | 创建时间 |
| `updated_at` | `TIMESTAMPTZ` | — | 是 | `DEFAULT NOW()` | 最近更新时间 |

### 3.10 `doulist_items`（片单条目关联表，带属性 M:N）

| 字段名 | 数据类型 | 主/外键 | 是否必填 | 约束 | 字段含义 |
| :--- | :--- | :--- | :---: | :--- | :--- |
| `doulist_id` | `BIGINT` | **PK, FK** → `doulists(id)` | 是 | `ON DELETE CASCADE` | 所属片单/书单 ID |
| `work_id` | `BIGINT` | **PK, FK** → `works(id)` | 是 | `ON DELETE CASCADE` | 收录作品 ID |
| `recommendation` | `TEXT` | — | 是 | `DEFAULT ''`, `CHECK (char_length(recommendation) <= 500)` | 推荐语 |
| `created_at` | `TIMESTAMPTZ` | — | 是 | `DEFAULT NOW()` | 加入列表时间 |

### 3.11 `user_follows`（用户关注表，自关联 M:N）

| 字段名 | 数据类型 | 主/外键 | 是否必填 | 约束 | 字段含义 |
| :--- | :--- | :--- | :---: | :--- | :--- |
| `follower_id` | `BIGINT` | **PK, FK** → `users(id)` | 是 | `ON DELETE CASCADE` | 关注发起方用户 ID |
| `followee_id` | `BIGINT` | **PK, FK** → `users(id)` | 是 | `ON DELETE CASCADE`, `CHECK (follower_id <> followee_id)` | 被关注方用户 ID |
| `created_at` | `TIMESTAMPTZ` | — | 是 | `DEFAULT NOW()` | 关注时间 |

---

## 四、设计思路与核心问题论证（必答部分）

### 4.1 为什么要这样拆表？

如果将所有数据混在一张或两张大表中，会出现严重的插入/更新/删除异常与数据冗余。本设计严格遵循第三范式（3NF），关键拆表考量如下：

1. **为什么将“标签”拆分为 `tags` + `work_tags`，而不是在 `works` 中用逗号字符串或数组存储？**
   - 若存成 `"犯罪,剧情"` 字符串，按标签精确筛选会产生全表模糊扫描，且无法保证标签命名统一；
   - 拆成 `tags` 字典表与 `work_tags` 关联表后，每个标签仅保存一份规范名称（`UNIQUE(name)`），既支持高效的 B-tree 索引等值反查，也能轻松统计每个标签下的作品数量。
2. **为什么将“观影/阅读状态（`user_work_status`）”与“评分短评（`reviews`）”拆成两张表？**
   - 业务上，用户点击“想看”或“在看”时往往尚未完片，不应强迫打分；同理，用户删除自己某条短评时，不应丢失其“看过”的历史状态记录；
   - 若强行合并为一张表，`rating` 被迫允许 `NULL`，不仅破坏约束语义，还会污染聚合统计与唯一索引设计；拆表后 `reviews.rating` 可严格限定 `NOT NULL CHECK (rating BETWEEN 1 AND 5)`，数据语义高度纯净。
3. **为什么要区分 `works.douban_rating` 与本站 `avg_rating`？**
   - 豆瓣站外总分（如 9.7 分，十分制）来自数百万豆瓣历史用户，而本地系统初始只导入了少量公开短评（每部 5～6 条，五星制）。如果直接将豆瓣总分当成本站 `avg_rating`，新用户一旦打出 1 星就会出现“平均分、总人数与 1～5 星分布对不上”的逻辑割裂；
   - 本设计将 `douban_rating` 独立保留为“豆瓣原始参考分”，而本站 `avg_rating`、`rating_count` 及 1～5 星分布 **100% 由 `reviews` 表实时计算同步**，开箱即完全自洽。
4. **为什么同时支持电影与图书且在 `works` 中引入 `metadata JSONB`？**
   - 电影与图书在评分、标签、状态、短评、片单上共享同一套核心模型，统一抽象为 `works` 避免建两套重复表（如 `movie_reviews` 和 `book_reviews`）；同时利用 PostgreSQL 原生 `JSONB` 存放两品类差异化元数据（片长/主演 vs 出版社/ISBN），兼具关系范式的严谨性与模式扩展性。

---

### 4.2 表与表之间的关系（一对多、多对多）是如何设计的？

| 关系类型 | 涉及表 | 实现方式 | 级联策略与约束细节 |
| :--- | :--- | :--- | :--- |
| **1 : N（一对多）** | `users` → `user_sessions`<br>`users` → `doulists`<br>`users` → `reviews`<br>`works` → `reviews` | 在“多”方放置外键指向“一”方主键 | 均配置 `ON DELETE CASCADE`：注销用户或下架作品时自动清理孤儿会话、片单和短评，且触发器联动回退对应作品统计 |
| **M : N（纯多对多）** | `works` ↔ `tags`<br>`users` ↔ `reviews`（点赞） | 独立中间表 `work_tags`、`review_likes`，使用两列联合作为**复合主键** | 复合主键天然保证同一作品不重复贴同一标签、同一用户不重复点赞同一短评 |
| **带属性的 M : N** | `users` ↔ `works`（状态）<br>`doulists` ↔ `works`（收录） | 中间表 `user_work_status` 携带 `status` 与 `updated_at`；`doulist_items` 携带 `recommendation`（推荐语）与 `created_at` | `doulist_items` 复合主键 `(doulist_id, work_id)` 防止同一作品重复加入同一列表 |
| **自关联 M : N** | `users` ↔ `users`（关注） | `user_follows(follower_id, followee_id)` 双外键均引用 `users(id)` | 复合主键防止重复关注；`CHECK (follower_id <> followee_id)` 从数据库层彻底拦截关注自己 |

---

### 4.3 用了哪些约束和索引，分别为了解决什么问题？

#### A. 数据完整性约束清单

| 约束类型 | 作用位置 | 解决的业务问题 |
| :--- | :--- | :--- |
| `PRIMARY KEY` | 全部 11 张表（单列代理键或复合主键） | 保证实体唯一标识及 M:N 关系天然去重 |
| `FOREIGN KEY (... ON DELETE CASCADE)` | 全部 9 张关联/子表 | 维护引用完整性，杜绝悬挂外键与孤儿记录 |
| `UNIQUE` | `users(username)`、`tags(name)`、`works(work_type, douban_id)`、`reviews(user_id, work_id)` | 防止重名注册、重名标签、爬虫重复导入、**同一用户对同一作品重复刷分** |
| `NOT NULL` + 非空长度 `CHECK` | `username`（≥2）、`nickname`（≥1）、`title`（≥1）、`creator`（≥1）、`tags.name`（≥1） | 防止仅含空白字符的无效数据入库 |
| 取值范围 / 枚举 `CHECK` | `reviews.rating BETWEEN 1 AND 5`<br>`user_work_status.status IN ('wish','doing','done')`<br>`works.work_type IN ('movie','book','music')`<br>`works.release_year BETWEEN 1 AND 2100`<br>`works.douban_rating BETWEEN 0.0 AND 10.0` | 拦截非法分值（如 0 星或 6 星）、非法状态枚举与异常年份（下限设为 1 以兼容古代典籍初版时间） |
| 关系逻辑 `CHECK` | `user_follows`: `CHECK (follower_id <> followee_id)`<br>`user_sessions`: `CHECK (expires_at > created_at)` | 数据库底层强制拦截“自己关注自己”与无效会话过期时间 |

#### B. 索引设计与实测验证（`EXPLAIN (ANALYZE, BUFFERS)`）

针对不同查询模式，本项目共建立 19 个针对性索引，关键索引设计如下：

1. **子串模糊检索加速（GIN + `pg_trgm`）**：`idx_works_title_trgm`、`idx_works_creator_trgm`。普通 B-tree 无法加速前导通配符查询 `ILIKE '%关键词%'`，引入 PostgreSQL 官方三元组扩展 `pg_trgm` 后，中英文任意子串匹配均可走 GIN 位图索引。
2. **标签反查与多条件筛选**：`idx_work_tags_tag_work (tag_id, work_id)`，使“按标签筛选作品”先定位 `tag_id` 再对 `work_tags` 执行 **Index-Only Scan**。
3. **高分榜单免排序索引**：`idx_works_leaderboard (avg_rating DESC, rating_count DESC, id ASC)` 与 `idx_works_type_leaderboard (work_type, avg_rating DESC, rating_count DESC)`，列顺序与 `ORDER BY` 完全对齐，避免额外文件排序。
4. **星级分布与关注动态索引**：`idx_reviews_work_rating (work_id, rating)` 加速单作品 1～5 星计数；`idx_reviews_user_created (user_id, created_at DESC)` 与 `idx_user_follows_followee (followee_id, created_at DESC)` 加速关注动态时间线与粉丝列表读取。

在导入 30 部作品、160 条短评后，使用 [tests/explain_analyze.sql](../tests/explain_analyze.sql)（设定 `enable_seqscan = OFF` 观察索引计划）实测得到以下真实执行计划：

```sql
-- 查询 1：作品名称子串模糊搜索（WHERE title ILIKE '%霸王%'）
Bitmap Heap Scan on works  (cost=768.19..772.20 rows=1 width=38) (actual time=0.045..0.093 rows=1 loops=1)
  Recheck Cond: ((title)::text ~~* '%霸王%'::text)
  Buffers: shared hit=30
  ->  Bitmap Index Scan on idx_works_title_trgm  (cost=0.00..768.19 rows=1 width=0) (actual time=0.031..0.032 rows=49 loops=1)
        Index Cond: ((title)::text ~~* '%霸王%'::text)
Planning Time: 1.424 ms | Execution Time: 0.258 ms

-- 查询 2：按标签筛选并按均分降序（WHERE t.name = '剧情' ORDER BY w.avg_rating DESC LIMIT 20）
Limit  (cost=19.05..19.05 rows=2 width=29) (actual time=0.077..0.079 rows=17 loops=1)
  ->  Sort  (cost=19.05..19.05 rows=2 width=29)
        ->  Nested Loop
              ->  Nested Loop
                    ->  Index Scan using tags_name_key on tags t  (actual time=0.009..0.009 rows=1 loops=1)
                    ->  Index Only Scan using idx_work_tags_tag_work on work_tags wt  (actual time=0.007..0.009 rows=17 loops=1)
              ->  Index Scan using works_pkey on works w  (actual time=0.001..0.001 rows=1 loops=17)
Planning Time: 1.691 ms | Execution Time: 0.142 ms

-- 查询 3：高分榜单（ORDER BY avg_rating DESC, rating_count DESC, id ASC LIMIT 20）
Limit  (cost=0.14..57.79 rows=20 width=33) (actual time=0.142..0.157 rows=20 loops=1)
  ->  Index Scan using idx_works_leaderboard on works  (actual time=0.142..0.155 rows=20 loops=1)
Planning Time: 0.061 ms | Execution Time: 0.170 ms

-- 查询 4：星级分布统计（COUNT(*) FILTER (WHERE rating = ...) WHERE work_id = 1）
Aggregate  (cost=9.64..9.65 rows=1 width=40) (actual time=0.029..0.030 rows=1 loops=1)
  ->  Bitmap Heap Scan on reviews  (actual time=0.024..0.026 rows=5 loops=1)
        ->  Bitmap Index Scan on idx_reviews_work_rating  (actual time=0.021..0.022 rows=10 loops=1)
Planning Time: 0.539 ms | Execution Time: 0.064 ms
```

> **说明**：在 30 行小表上 PostgreSQL 优化器默认倾向顺序扫描，因此测试时关闭 `enable_seqscan` 以验证索引结构本身的有效性；当作品与短评规模增长至万级以上时，上述索引均会由优化器自动选中（查询 3 甚至完全省去了 `Sort` 算子）。

---

### 4.4 作品的平均分与评分人数是如何统计或同步更新的？

为了兼顾**榜单读取性能（无需每次全表 `GROUP BY`）**与**强一致准确性（杜绝应用层漏改或浮点误差）**，系统采用了 **“冗余整型累加 + PostgreSQL 生成列 + PL/pgSQL 触发器 + 聚合视图”** 四重组合方案：

1. **消除浮点累加漂移的字段设计**
   - `works` 表不直接让触发器去反算平均分（`new_avg = (old_avg * n + r) / (n + 1)` 会随四舍五入逐步漂移），而是只维护精确的整型字段 `rating_count`（评分总人数）与 `rating_sum`（星级总和）。
   - 将 `avg_rating` 定义为 PostgreSQL 12+ 原生 **存储生成列（`GENERATED ALWAYS AS ... STORED`）**：
     ```sql
     avg_rating NUMERIC(3,2) GENERATED ALWAYS AS (
         CASE
             WHEN rating_count = 0 THEN 0.00
             ELSE ROUND(rating_sum::numeric / rating_count, 2)
         END
     ) STORED
     ```
   - 任何对 `rating_count` 或 `rating_sum` 的更新都会由存储引擎在同一行写入时自动重算 `avg_rating`，并且允许直接在其上建立 B-tree 榜单索引。

2. **数据库层全场景触发器同步（不依赖后端代码）**
   - 触发器 `trg_reviews_sync_work_stats` 监听 `reviews` 表的 `AFTER INSERT OR UPDATE OF rating, work_id OR DELETE`：
     - **新增评分（`INSERT`）**：`rating_count + 1`，`rating_sum + NEW.rating`；
     - **修改评分（`UPDATE`）**：同作品仅调整差值 `NEW.rating - OLD.rating`；若跨作品迁移则一减一加；
     - **删除评分（`DELETE`，含用户注销触发的 `ON DELETE CASCADE` 级联删除）**：`GREATEST(rating_count - 1, 0)`、`GREATEST(rating_sum - OLD.rating, 0)`；
     - **清空短评表（`AFTER TRUNCATE`）**：配套语句级触发器 `trg_reviews_truncate_reset` 重置全表统计归零。
   - **并发安全性**：触发器在事务内执行 `UPDATE works ... WHERE id = ...` 时会自动获取目标 `works` 行的行级排他锁（Row Exclusive Lock），确保同一部热门作品被多个用户并发打分时增量更新严格串行化、绝不丢失计数。
   - 同理，短评点赞数 `reviews.like_count` 由触发器 `trg_review_likes_sync_count` 在 `review_likes` 增删时原子同步维护。

3. **星级分布与高分榜单视图**
   - **`v_work_rating_distribution`**：利用 PostgreSQL 原生标准语法 `COUNT(r.id) FILTER (WHERE r.rating = k)`，在单次表/索引扫描内一次性输出每部作品的 5 星到 1 星分布计数，无须写 5 次子查询。
   - **`v_work_leaderboard`**：使用窗口函数 `RANK() OVER (ORDER BY avg_rating DESC, rating_count DESC, id ASC)` 与 `RANK() OVER (PARTITION BY work_type ...)` 动态计算全站总榜排名与品类分类排名。
