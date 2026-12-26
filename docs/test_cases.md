# 新豆瓣（New Douban）测试用例与实测报告

本文档严格对照项目测试要求（涵盖 7 大核心功能与约束类别），结合 **PostgreSQL 约束/触发器直测**、**`pytest` 端到端 API 自动化测试** 及 **真实 HTTP 接口与 SQL 执行计划验证**，完整记录测试步骤、输入、预期输出与实测结果。

---

## 一、自动化测试总览

- **测试命令**：`.venv\Scripts\python.exe -m pytest -v`
- **测试环境**：Windows + Python 3.14.7 + PostgreSQL 16 (`newdouban-pg`, `127.0.0.1:5433`)
- **测试隔离机制**：[tests/conftest.py](../tests/conftest.py) 在每项用例结束后自动清理 `utest_%` 前缀测试用户与 `test_%` 作品，确保已导入的豆瓣示例数据保持完整。
- **执行结果**：**12 项测试全部通过（`12 passed in 1.36s`）**。

```text
tests/test_api.py::test_1_seed_data_and_works_query PASSED                      [  8%]
tests/test_api.py::test_2_auth_register_login_logout_and_profile PASSED         [ 16%]
tests/test_api.py::test_3_search_tag_filter_and_detail PASSED                   [ 25%]
tests/test_api.py::test_4_5_6_status_reviews_constraints_and_stats_sync PASSED  [ 33%]
tests/test_api.py::test_7_community_doulists_likes_follows_and_feed PASSED      [ 41%]
tests/test_db_constraints.py::test_unique_username_constraint PASSED            [ 50%]
tests/test_db_constraints.py::test_unique_review_per_user_work_and_rating_check PASSED [ 58%]
tests/test_db_constraints.py::test_work_status_check_constraint PASSED          [ 66%]
tests/test_db_constraints.py::test_review_like_uniqueness_and_trigger_count PASSED [ 75%]
tests/test_db_constraints.py::test_follow_constraints_no_self_and_no_duplicate PASSED [ 83%]
tests/test_db_constraints.py::test_doulist_item_uniqueness PASSED               [ 91%]
tests/test_db_constraints.py::test_rating_stats_trigger_and_generated_avg PASSED [100%]
```

---

## 二、7 大类测试用例详细记录

### 类别 1：示例数据导入与查询测试

| 用例编号 | 测试步骤 | 输入 | 预期输出 | 实际结果 | 状态 |
| :--- | :--- | :--- | :--- | :--- | :---: |
| **TC-01** | 1. 启动 PostgreSQL 并初始化 `db/schema.sql`<br>2. 执行 `scripts/import_data.py` | 清洗文件 `data/cleaned_works.json`（20 部电影、10 本图书、46 个标签、143 名短评用户、160 条短评）及 3 个内置社区策展片单 | 全部表导入成功，且触发器计算的 `rating_count` / `avg_rating` 与 `reviews` 实时聚合完全一致 | 新增 160 条短评与 3 个社区片单；库内电影 20 部、图书 10 部、标签 46 个、种子用户 146 名（143 名短评用户 + 3 名策展用户）、短评 160 条、片单 3 个；`[校验通过]` 一致性断言无偏差 | 通过 |
| **TC-02** | 重复执行一次 `scripts/import_data.py` 验证幂等性 | 同一份 `cleaned_works.json` | 事务不报错，不产生重复作品、短评或片单，统计值不变 | `本次新增短评数 : 0`、`本次新增片单数 : 0`，全部数量与第一次完全相同，一致性校验通过 | 通过 |
| **TC-03** | 调用 `GET /api/works?limit=100` 及 `GET /api/health` | `limit=100` | HTTP 200；返回作品包含 `movie` 与 `book` 双品类，每部作品附带非空 `tags` 和初始 `avg_rating` | 返回 `total=30`，同时包含 `movie` 与 `book`，示例作品含标签与 `rating_count >= 1`（`test_1_seed_data_and_works_query`） | 通过 |

### 类别 2：用户注册与登录测试

| 用例编号 | 测试步骤 | 输入 | 预期输出 | 实际结果 | 状态 |
| :--- | :--- | :--- | :--- | :--- | :---: |
| **TC-04** | 调用 `POST /api/auth/register` 注册新用户 | `{username: "utest_...", password: "pass1234", nickname: "小林"}` | HTTP 201，返回用户信息及有效 Bearer `token` | 返回 201 及新用户 ID 与会话令牌（`test_2_auth_register_login_logout_and_profile`） | 通过 |
| **TC-05** | 使用已存在的 `username` 再次调用 `POST /api/auth/register` | 同上重复 `username` | 数据库 `users_username_key` 唯一约束触发，接口返回 HTTP 409 | 精确返回 HTTP 409 Conflict（“该用户名已被注册”） | 通过 |
| **TC-06** | 分别用错误密码与正确密码调用 `POST /api/auth/login` | 错误密码 `"wrong_password"` / 正确密码 `"pass1234"` | 错误返回 HTTP 401；正确返回 HTTP 200 与新 `token` | 错误密码返回 401；正确密码返回 200 与有效新令牌 | 通过 |
| **TC-07** | 调用 `GET /api/users/me/profile`，随后调用 `POST /api/auth/logout` 并再次访问个人主页 | 携带登录后的 Bearer `token` | 登录态访问个人主页返回 200；登出返回 200 后，同一 `token` 再访问返回 401 | 登出前返回 200（匹配当前用户 ID）；登出后会话记录被删除，再次请求返回 401 | 通过 |

### 类别 3：作品搜索与按标签筛选测试

| 用例编号 | 测试步骤 | 输入 | 预期输出 | 实际结果 | 状态 |
| :--- | :--- | :--- | :--- | :--- | :---: |
| **TC-08** | 调用 `GET /api/works` 按作品名称关键词模糊搜索 | `q=<作品前2字>` | HTTP 200，返回匹配该子串的作品列表 | 成功检索到目标作品，且 `EXPLAIN ANALYZE` 验证 `idx_works_title_trgm` GIN 索引生效（0.258 ms） | 通过 |
| **TC-09** | 先获取 `GET /api/tags`，再调用 `GET /api/works?tag=<标签>` | 有效标签名（如 `"剧情"`） | HTTP 200，返回结果中的每部作品均包含该标签 | 返回结果全部包含目标标签，`EXPLAIN ANALYZE` 走 `idx_work_tags_tag_work` 索引扫描（0.142 ms） | 通过 |
| **TC-10** | 按品类筛选并访问作品详情 `GET /api/works/{id}` | `work_type="book"`；作品 ID | 返回全为图书；详情接口包含 `work`、`tags`、`distribution`、`reviews` 全部字段 | 图书筛选全部返回 `book`；详情页返回完整基本字段、标签数组、星级分布及短评列表 | 通过 |

### 类别 4：状态标记、评分与短评测试（发表、修改、删除）

| 用例编号 | 测试步骤 | 输入 | 预期输出 | 实际结果 | 状态 |
| :--- | :--- | :--- | :--- | :--- | :---: |
| **TC-11** | 登录后调用 `PUT /api/works/{id}/status` 标记作品状态 | 合法值 `{status: "wish"}` 与非法值 `{status: "wrong"}` | 非法值被 PG `CHECK` 拦截返回 400；合法值返回 200 并更新状态 | `"wrong"` 返回 400；`"wish"` 返回 200 且记录 `status="wish"` | 通过 |
| **TC-12** | 调用 `POST /api/works/{id}/reviews` 发表短评 | `{rating: 1, content: "测试一条1星短评"}` | HTTP 201，成功写入 `reviews` 并返回短评 ID | 返回 201 及新短评 ID，同时自动标记默认 `done` 状态 | 通过 |
| **TC-13** | 作者本人与非作者分别调用 `PUT /api/reviews/{id}` 修改短评 | 他人请求 `{rating: 5, content: "越权"}`；本人请求 `{rating: 5, content: "二刷改五星"}` | 他人修改返回 HTTP 403；本人修改返回 HTTP 200 | 非作者返回 403；作者本人返回 200 且评分更新为 5 | 通过 |
| **TC-14** | 非作者与作者本人分别调用 `DELETE /api/reviews/{id}` 删除短评 | 短评 ID | 他人删除返回 HTTP 403；本人删除返回 HTTP 200 | 非作者返回 403；作者本人返回 200，短评从库中删除 | 通过 |

### 类别 5：数据库约束拦截测试（SQL 直测 + API 层）

| 用例编号 | 测试步骤 | 输入 | 预期输出 | 实际结果 | 状态 |
| :--- | :--- | :--- | :--- | :--- | :---: |
| **TC-15** | 绕过后端直接向 PG `users` 插入重复 `username`（`test_unique_username_constraint`） | 相同 `username` | 抛出 `psycopg.errors.UniqueViolation` | 精确捕获 `UniqueViolation`，事务回滚 | 通过 |
| **TC-16** | 同一用户对同一作品重复插入 `reviews`（SQL 直测与 `POST /reviews` API） | 同一 `(user_id, work_id)` | SQL 层抛出 `UniqueViolation`（`uq_reviews_user_work`）；API 返回 HTTP 409 | SQL 抛出 `UniqueViolation`；API 返回 HTTP 409（杜绝重复刷分） | 通过 |
| **TC-17** | 插入非法分值 `0`、`6`、`NULL` 到 `reviews`（SQL 直测与 API） | `rating = 0 / 6 / NULL` | SQL 层分别触发 `CheckViolation`（`chk_reviews_rating`）与 `NotNullViolation`；API 返回 400/422 | `0` 与 `6` 触发 `CheckViolation`；`NULL` 触发 `NotNullViolation`；API 返回 422 | 通过 |
| **TC-18** | 插入非法状态 `'invalid_status'` 到 `user_work_status` | `status = 'invalid_status'` | SQL 层触发 `CheckViolation`（`chk_user_work_status`） | 精确捕获 `CheckViolation` | 通过 |
| **TC-19** | 同一用户对同一短评重复插入 `review_likes`（SQL 与 API） | 重复 `(user_id, review_id)` | SQL 层抛出 `UniqueViolation`；API 返回 409（且自赞返回 400） | SQL 抛出 `UniqueViolation`；API 自赞返回 400、重复点赞返回 409 | 通过 |
| **TC-20** | 向 `user_follows` 插入“关注自己”与“重复关注” | `(u1, u1)` 与重复 `(u1, u2)` | 关注自己触发 `CheckViolation`（`chk_no_self_follow`）；重复关注触发 `UniqueViolation`；API 返回 400 与 409 | SQL 分别捕获 `CheckViolation` 与 `UniqueViolation`；API 分别返回 400 与 409 | 通过 |
| **TC-21** | 向同一 `doulists` 重复添加同一作品到 `doulist_items` | 重复 `(doulist_id, work_id)` | SQL 层抛出 `UniqueViolation`；API 返回 409 | SQL 捕获 `UniqueViolation`；API 返回 409 | 通过 |

### 类别 6：评分统计实时同步测试

| 用例编号 | 测试步骤 | 输入 | 预期输出 | 实际结果 | 状态 |
| :--- | :--- | :--- | :--- | :--- | :---: |
| **TC-22** | SQL 直测向新建测试作品依次插入 5 星、2 星，再将 2 星改 4 星，最后删掉 5 星（`test_rating_stats_trigger_and_generated_avg`） | 初始 `0` → `+5, +2` → `2→4` → `-5` | `rating_count`/`rating_sum`/`avg_rating` 与 `v_work_rating_distribution` 依次为 `(0,0,0.0)` → `(2,7,3.5)` → `(2,9,4.5)` → `(1,4,4.0)` | 每一步断言完全吻合，且 `star_5`/`star_4`/`star_2` 分布精准联动 | 通过 |
| **TC-23** | 通过 API 对作品发表 1 星短评 → 修改为 5 星 → 删除短评，并查询 `GET /api/works/{id}` 与 `/api/works/leaderboard` | 1 星 → 改 5 星 → 删除 | 评分人数、总和、`star_1`/`star_5` 分布随之实时增减，榜单始终按均分降序排列 | 发表后 `rating_count=c0+1, star_1+1`；修改后 `star_1` 减回、`star_5+1`；删除后精准还原至 `c0, s0`；榜单有序 | 通过 |

### 类别 7：社区互动功能测试（片单、点赞、关注与动态）

| 用例编号 | 测试步骤 | 输入 | 预期输出 | 实际结果 | 状态 |
| :--- | :--- | :--- | :--- | :--- | :---: |
| **TC-24** | 创建片单 → 加入两部作品并写推荐语 → 查看详情（含浏览器验证查看其他用户的 3 个示例片单及用户主页弹窗跳转） → 他人尝试删除 → 本人移出作品并删除片单 | `title="我的精选片单"`，`w1, w2` | 创建返回 201；加条目返回 201；可筛选/浏览他人片单及其收录作品；他人删返回 403；移出后列表剩 1 部；删片单后查询返回 404 | 全流程步骤结果 100% 符合预期（`test_7_community_doulists_likes_follows_and_feed`），前端「全部 / 其他用户 / 我创建的」筛选与用户主页跳转片单均正常可用 | 通过 |
| **TC-25** | 用户 A 对用户 B 的短评点赞（“有用”）后再取消点赞 | `review_id` | 点赞后 `like_count` 从 0 变为 1；取消点赞后回退为 0 | 数据库触发器精确同步 `like_count`：0 → 1 → 0 | 通过 |
| **TC-26** | 用户 A 关注用户 B → 查询关注/粉丝列表与 `/api/feed`（含前端点击「我的主页」关注/粉丝按钮打开可滑动弹窗切换与关注/取关） → 取消关注再查 `/api/feed` | `u1` 关注 `u2` | 关注后 `u1` 关注列表含 `u2`、`u2` 粉丝列表含 `u1`、`/api/feed` 出现 `u2` 的最新短评；取关后该动态消失；弹窗可滚动浏览并实时返回 `is_following` | 列表、动态流及可滑动关注/粉丝弹窗结果 100% 准确 | 通过 |

---

## 三、在线服务冒烟验证结果

启动 Uvicorn 服务（`127.0.0.1:8000`）并通过真实 HTTP 请求探针验证：

| 验证接口 | HTTP 状态码 | 实测返回要点 |
| :--- | :---: | :--- |
| `GET /api/health` | `200 OK` | `{"status": "ok", "database": "newdouban"}` |
| `GET /` | `200 OK` | 成功返回极简前端页面 HTML（6,441 字节） |
| `GET /api/works?limit=3` | `200 OK` | `total=30`，首条记录《肖申克的救赎》 |
| `GET /api/works/leaderboard?limit=3` | `200 OK` | 榜首《肖申克的救赎》，实时均分 `5.00` |
| `GET /api/tags` | `200 OK` | 返回全部 `46` 个已关联作品的标签 |
| `GET /docs` | `200 OK` | Swagger UI 交互文档正常加载 |
