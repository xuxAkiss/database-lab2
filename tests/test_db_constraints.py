from __future__ import annotations

import pytest
from psycopg import errors as pg_errors

from tests.conftest import unique_username


def _create_user(pg_conn, username: str | None = None, nickname: str = "测试用户") -> int:
    uname = username or unique_username()
    row = pg_conn.execute(
        """
        INSERT INTO users (username, password_hash, nickname, bio, is_seed)
        VALUES (%s, 'scrypt$test$00', %s, 'test bio', FALSE)
        RETURNING id
        """,
        (uname, nickname),
    ).fetchone()
    pg_conn.commit()
    return row["id"]


def _create_work(pg_conn, suffix: str = "1") -> int:
    row = pg_conn.execute(
        """
        INSERT INTO works (douban_id, work_type, title, release_year, creator)
        VALUES (%s, 'movie', %s, 2024, '测试导演')
        RETURNING id
        """,
        (f"test_{suffix}_{unique_username('')}", f"测试电影_{suffix}"),
    ).fetchone()
    pg_conn.commit()
    return row["id"]


def test_unique_username_constraint(pg_conn):
    uname = unique_username()
    _create_user(pg_conn, username=uname)
    with pytest.raises(pg_errors.UniqueViolation):
        pg_conn.execute(
            """
            INSERT INTO users (username, password_hash, nickname)
            VALUES (%s, 'scrypt$test$00', '重复用户')
            """,
            (uname,),
        )
    pg_conn.rollback()


def test_unique_review_per_user_work_and_rating_check(pg_conn):
    uid = _create_user(pg_conn)
    wid = _create_work(pg_conn, "rev")

    # 1. 非法分值 0 与 6 被 CHECK 拦截
    for bad_rating in (0, 6):
        with pytest.raises(pg_errors.CheckViolation):
            pg_conn.execute(
                "INSERT INTO reviews (user_id, work_id, rating, content) VALUES (%s, %s, %s, 'bad')",
                (uid, wid, bad_rating),
            )
        pg_conn.rollback()

    # 2. NULL 评分被 NOT NULL 拦截
    with pytest.raises(pg_errors.NotNullViolation):
        pg_conn.execute(
            "INSERT INTO reviews (user_id, work_id, rating, content) VALUES (%s, %s, NULL, 'null')",
            (uid, wid),
        )
    pg_conn.rollback()

    # 3. 合法评分写入成功
    pg_conn.execute(
        "INSERT INTO reviews (user_id, work_id, rating, content) VALUES (%s, %s, 5, '很棒')",
        (uid, wid),
    )
    pg_conn.commit()

    # 4. 同一用户对同一作品重复打分被 uq_reviews_user_work 拦截
    with pytest.raises(pg_errors.UniqueViolation):
        pg_conn.execute(
            "INSERT INTO reviews (user_id, work_id, rating, content) VALUES (%s, %s, 4, '想刷分')",
            (uid, wid),
        )
    pg_conn.rollback()


def test_work_status_check_constraint(pg_conn):
    uid = _create_user(pg_conn)
    wid = _create_work(pg_conn, "status")

    with pytest.raises(pg_errors.CheckViolation):
        pg_conn.execute(
            "INSERT INTO user_work_status (user_id, work_id, status) VALUES (%s, %s, 'invalid_status')",
            (uid, wid),
        )
    pg_conn.rollback()


def test_review_like_uniqueness_and_trigger_count(pg_conn):
    author_id = _create_user(pg_conn, nickname="作者")
    liker_id = _create_user(pg_conn, nickname="点赞者")
    wid = _create_work(pg_conn, "like")

    rev = pg_conn.execute(
        "INSERT INTO reviews (user_id, work_id, rating, content) VALUES (%s, %s, 4, '不错') RETURNING id",
        (author_id, wid),
    ).fetchone()
    review_id = rev["id"]
    pg_conn.commit()

    # 点赞成功，触发器自动增加 like_count
    pg_conn.execute(
        "INSERT INTO review_likes (user_id, review_id) VALUES (%s, %s)",
        (liker_id, review_id),
    )
    pg_conn.commit()

    cnt_row = pg_conn.execute("SELECT like_count FROM reviews WHERE id = %s", (review_id,)).fetchone()
    assert cnt_row["like_count"] == 1

    # 重复点赞被主键拦截
    with pytest.raises(pg_errors.UniqueViolation):
        pg_conn.execute(
            "INSERT INTO review_likes (user_id, review_id) VALUES (%s, %s)",
            (liker_id, review_id),
        )
    pg_conn.rollback()

    # 取消点赞，触发器自动减少 like_count
    pg_conn.execute(
        "DELETE FROM review_likes WHERE user_id = %s AND review_id = %s",
        (liker_id, review_id),
    )
    pg_conn.commit()
    cnt_row2 = pg_conn.execute("SELECT like_count FROM reviews WHERE id = %s", (review_id,)).fetchone()
    assert cnt_row2["like_count"] == 0


def test_follow_constraints_no_self_and_no_duplicate(pg_conn):
    u1 = _create_user(pg_conn, nickname="用户A")
    u2 = _create_user(pg_conn, nickname="用户B")

    # 禁止关注自己
    with pytest.raises(pg_errors.CheckViolation):
        pg_conn.execute(
            "INSERT INTO user_follows (follower_id, followee_id) VALUES (%s, %s)",
            (u1, u1),
        )
    pg_conn.rollback()

    # 正常关注
    pg_conn.execute(
        "INSERT INTO user_follows (follower_id, followee_id) VALUES (%s, %s)",
        (u1, u2),
    )
    pg_conn.commit()

    # 禁止重复关注
    with pytest.raises(pg_errors.UniqueViolation):
        pg_conn.execute(
            "INSERT INTO user_follows (follower_id, followee_id) VALUES (%s, %s)",
            (u1, u2),
        )
    pg_conn.rollback()


def test_doulist_item_uniqueness(pg_conn):
    uid = _create_user(pg_conn)
    wid = _create_work(pg_conn, "dl")
    dl = pg_conn.execute(
        "INSERT INTO doulists (user_id, title, description) VALUES (%s, '测试片单', 'desc') RETURNING id",
        (uid,),
    ).fetchone()
    dl_id = dl["id"]
    pg_conn.commit()

    pg_conn.execute(
        "INSERT INTO doulist_items (doulist_id, work_id, recommendation) VALUES (%s, %s, '推荐')",
        (dl_id, wid),
    )
    pg_conn.commit()

    with pytest.raises(pg_errors.UniqueViolation):
        pg_conn.execute(
            "INSERT INTO doulist_items (doulist_id, work_id, recommendation) VALUES (%s, %s, '重复添加')",
            (dl_id, wid),
        )
    pg_conn.rollback()


def test_rating_stats_trigger_and_generated_avg(pg_conn):
    u1 = _create_user(pg_conn, nickname="评委1")
    u2 = _create_user(pg_conn, nickname="评委2")
    wid = _create_work(pg_conn, "stats")

    # 初始值为 0
    w0 = pg_conn.execute(
        "SELECT rating_count, rating_sum, avg_rating FROM works WHERE id = %s", (wid,)
    ).fetchone()
    assert (w0["rating_count"], w0["rating_sum"], float(w0["avg_rating"])) == (0, 0, 0.0)

    # 插入 5 星和 2 星 -> count=2, sum=7, avg=3.50
    r1 = pg_conn.execute(
        "INSERT INTO reviews (user_id, work_id, rating, content) VALUES (%s, %s, 5, 'a') RETURNING id",
        (u1, wid),
    ).fetchone()["id"]
    r2 = pg_conn.execute(
        "INSERT INTO reviews (user_id, work_id, rating, content) VALUES (%s, %s, 2, 'b') RETURNING id",
        (u2, wid),
    ).fetchone()["id"]
    pg_conn.commit()

    w1 = pg_conn.execute(
        "SELECT rating_count, rating_sum, avg_rating FROM works WHERE id = %s", (wid,)
    ).fetchone()
    assert (w1["rating_count"], w1["rating_sum"], float(w1["avg_rating"])) == (2, 7, 3.5)

    # 修改 r2: 2 -> 4 -> count=2, sum=9, avg=4.50
    pg_conn.execute("UPDATE reviews SET rating = 4 WHERE id = %s", (r2,))
    pg_conn.commit()
    dist = pg_conn.execute(
        "SELECT * FROM v_work_rating_distribution WHERE work_id = %s", (wid,)
    ).fetchone()
    assert dist["total_ratings"] == 2
    assert float(dist["avg_rating"]) == 4.5
    assert dist["star_5"] == 1
    assert dist["star_4"] == 1
    assert dist["star_2"] == 0

    # 删除 r1 -> count=1, sum=4, avg=4.00
    pg_conn.execute("DELETE FROM reviews WHERE id = %s", (r1,))
    pg_conn.commit()
    w2 = pg_conn.execute(
        "SELECT rating_count, rating_sum, avg_rating FROM works WHERE id = %s", (wid,)
    ).fetchone()
    assert (w2["rating_count"], w2["rating_sum"], float(w2["avg_rating"])) == (1, 4, 4.0)
