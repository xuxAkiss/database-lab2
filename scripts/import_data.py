#!/usr/bin/env python3
"""
清洗后示例数据幂等入库脚本：
读取 data/cleaned_works.json，写入 PostgreSQL，并校验触发器维护的统计值 100% 一致。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

ROOT_DIR = Path(__file__).resolve().parent.parent
CLEAN_JSON_PATH = ROOT_DIR / "data" / "cleaned_works.json"
SEED_PASSWORD_HASH = "scrypt$seed_placeholder$00000000000000000000000000000000"

SAMPLE_CURATORS = [
    {
        "username": "seed_curator_movie",
        "nickname": "光影策展人",
        "bio": "收集值得反复重温的高分经典电影",
        "doulist_title": "人生必看的五部经典电影",
        "doulist_desc": "从希望、命运到记忆，每一部都值得安静看完。",
        "items": [
            ("movie", "1292052", "关于希望与自由最温柔也最有力量的故事。"),
            ("movie", "1291546", "半个世纪的时代风云与人物命运，华语影史巅峰。"),
            ("movie", "1292063", "笑着笑着就哭了，父爱在黑暗年代里的奇迹。"),
            ("movie", "1292001", "每个人心里都有一艘不愿靠岸的船。"),
            ("movie", "1291549", "音乐真的能把微光带进冷冰冰的高墙里。"),
        ],
    },
    {
        "username": "seed_curator_book",
        "nickname": "深夜书房",
        "bio": "偏爱古典名著、科幻与现实主义小说",
        "doulist_title": "深夜适合重读的精选书单",
        "doulist_desc": "涵盖古典文学、中国科幻与世界经典，适合慢读。",
        "items": [
            ("book", "1007305", "常读常新，每次看都能注意到不同的人物细节。"),
            ("book", "4913064", "平实克制的文字里藏着极强的生命韧性。"),
            ("book", "6518605", "把宇宙尺度的想象力拉到极致的中国硬科幻。"),
            ("book", "6082808", "魔幻外壳下写透了一个家族与时代的孤独。"),
            ("book", "4820710", "越往后读越令人脊背发凉的政治寓言。"),
        ],
    },
    {
        "username": "seed_curator_mix",
        "nickname": "跨媒介漫游者",
        "bio": "电影与图书一起看，探索相似主题的不同表达",
        "doulist_title": "科幻与想象力：影书联动片单",
        "doulist_desc": "把脑洞大开的电影与经典书目放在一起对照体验。",
        "items": [
            ("movie", "1889243", "硬核宇宙物理与亲情羁绊结合得恰到好处。"),
            ("movie", "3541415", "层层嵌套的梦境结构，二刷依然过瘾。"),
            ("movie", "2131459", "几乎没有台词的前半小时，情感表达满分。"),
            ("book", "24531956", "伴随一代人长大的魔法世界入口。"),
            ("book", "2035179", "篇幅短小却极其犀利的经典寓言。"),
        ],
    },
]


def main() -> int:
    load_dotenv(ROOT_DIR / ".env")
    database_url = os.environ.get(
        "DATABASE_URL",
        "postgresql://douban:douban_pass@127.0.0.1:5433/newdouban",
    )
    if not CLEAN_JSON_PATH.exists():
        print(f"[ERROR] 未找到清洗数据文件：{CLEAN_JSON_PATH}", file=sys.stderr)
        return 1

    payload = json.loads(CLEAN_JSON_PATH.read_text(encoding="utf-8"))
    users = payload.get("users", [])
    tags = payload.get("tags", [])
    works = payload.get("works", [])

    with psycopg.connect(database_url, row_factory=dict_row) as conn:
        with conn.transaction():
            user_id_by_username: dict[str, int] = {}
            for u in users:
                row = conn.execute(
                    """
                    INSERT INTO users (username, password_hash, nickname, bio, is_seed)
                    VALUES (%s, %s, %s, %s, TRUE)
                    ON CONFLICT (username) DO UPDATE SET
                        nickname = EXCLUDED.nickname
                    RETURNING id
                    """,
                    (u["username"], SEED_PASSWORD_HASH, u["nickname"], u["bio"]),
                ).fetchone()
                user_id_by_username[u["username"]] = row["id"]

            tag_id_by_name: dict[str, int] = {}
            for t in tags:
                row = conn.execute(
                    """
                    INSERT INTO tags (name)
                    VALUES (%s)
                    ON CONFLICT (name) DO UPDATE SET name = EXCLUDED.name
                    RETURNING id
                    """,
                    (t,),
                ).fetchone()
                tag_id_by_name[t] = row["id"]

            inserted_reviews = 0
            for w in works:
                w_row = conn.execute(
                    """
                    INSERT INTO works (
                        douban_id, work_type, title, original_title,
                        release_year, release_date, creator, summary,
                        cover_url, douban_rating, metadata
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                    ON CONFLICT (work_type, douban_id) DO UPDATE SET
                        title          = EXCLUDED.title,
                        original_title = EXCLUDED.original_title,
                        release_year   = EXCLUDED.release_year,
                        release_date   = EXCLUDED.release_date,
                        creator        = EXCLUDED.creator,
                        summary        = EXCLUDED.summary,
                        cover_url      = EXCLUDED.cover_url,
                        douban_rating  = EXCLUDED.douban_rating,
                        metadata       = EXCLUDED.metadata
                    RETURNING id
                    """,
                    (
                        w["douban_id"],
                        w["work_type"],
                        w["title"],
                        w["original_title"],
                        w["release_year"],
                        w["release_date"],
                        w["creator"],
                        w["summary"],
                        w["cover_url"],
                        w["douban_rating"],
                        json.dumps(w["metadata"], ensure_ascii=False),
                    ),
                ).fetchone()
                work_id = w_row["id"]

                for t in w["tags"]:
                    conn.execute(
                        """
                        INSERT INTO work_tags (work_id, tag_id)
                        VALUES (%s, %s)
                        ON CONFLICT (work_id, tag_id) DO NOTHING
                        """,
                        (work_id, tag_id_by_name[t]),
                    )

                for rev in w["reviews"]:
                    uid = user_id_by_username[rev["username"]]
                    res = conn.execute(
                        """
                        INSERT INTO reviews (user_id, work_id, rating, content, created_at, updated_at)
                        VALUES (%s, %s, %s, %s, %s::timestamptz, %s::timestamptz)
                        ON CONFLICT (user_id, work_id) DO NOTHING
                        RETURNING id
                        """,
                        (
                            uid,
                            work_id,
                            rev["rating"],
                            rev["content"],
                            rev["created_at"],
                            rev["created_at"],
                        ),
                    ).fetchone()
                    if res is not None:
                        inserted_reviews += 1

                    conn.execute(
                        """
                        INSERT INTO user_work_status (user_id, work_id, status)
                        VALUES (%s, %s, 'done')
                        ON CONFLICT (user_id, work_id) DO NOTHING
                        """,
                        (uid, work_id),
                    )

            inserted_doulists = 0
            for cur in SAMPLE_CURATORS:
                c_user = conn.execute(
                    """
                    INSERT INTO users (username, password_hash, nickname, bio, is_seed)
                    VALUES (%s, %s, %s, %s, TRUE)
                    ON CONFLICT (username) DO UPDATE SET
                        nickname = EXCLUDED.nickname,
                        bio      = EXCLUDED.bio
                    RETURNING id
                    """,
                    (cur["username"], SEED_PASSWORD_HASH, cur["nickname"], cur["bio"]),
                ).fetchone()
                c_uid = c_user["id"]

                dl_row = conn.execute(
                    "SELECT id FROM doulists WHERE user_id = %s AND title = %s",
                    (c_uid, cur["doulist_title"]),
                ).fetchone()
                if dl_row is None:
                    dl_row = conn.execute(
                        """
                        INSERT INTO doulists (user_id, title, description)
                        VALUES (%s, %s, %s)
                        RETURNING id
                        """,
                        (c_uid, cur["doulist_title"], cur["doulist_desc"]),
                    ).fetchone()
                    inserted_doulists += 1
                dl_id = dl_row["id"]

                for w_type, db_id, rec in cur["items"]:
                    w_row = conn.execute(
                        "SELECT id FROM works WHERE work_type = %s AND douban_id = %s",
                        (w_type, db_id),
                    ).fetchone()
                    if w_row is not None:
                        conn.execute(
                            """
                            INSERT INTO doulist_items (doulist_id, work_id, recommendation)
                            VALUES (%s, %s, %s)
                            ON CONFLICT (doulist_id, work_id) DO NOTHING
                            """,
                            (dl_id, w_row["id"], rec),
                        )

        # 事务提交后校验触发器与 GENERATED 列统计一致性
        mismatch_rows = conn.execute(
            """
            SELECT
                w.id,
                w.title,
                w.rating_count,
                w.rating_sum,
                w.avg_rating,
                COUNT(r.id)::INTEGER AS actual_count,
                COALESCE(SUM(r.rating), 0)::INTEGER AS actual_sum,
                CASE
                    WHEN COUNT(r.id) = 0 THEN 0.00
                    ELSE ROUND(AVG(r.rating)::numeric, 2)
                END AS actual_avg
            FROM works w
            LEFT JOIN reviews r ON r.work_id = w.id
            GROUP BY w.id, w.title, w.rating_count, w.rating_sum, w.avg_rating
            HAVING
                w.rating_count <> COUNT(r.id)
                OR w.rating_sum <> COALESCE(SUM(r.rating), 0)
                OR w.avg_rating <> (
                    CASE
                        WHEN COUNT(r.id) = 0 THEN 0.00
                        ELSE ROUND(AVG(r.rating)::numeric, 2)
                    END
                )
            """
        ).fetchall()

        summary = conn.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM works WHERE work_type = 'movie') AS movie_count,
                (SELECT COUNT(*) FROM works WHERE work_type = 'book')  AS book_count,
                (SELECT COUNT(*) FROM tags)                            AS tag_count,
                (SELECT COUNT(*) FROM users WHERE is_seed = TRUE)      AS seed_user_count,
                (SELECT COUNT(*) FROM reviews)                         AS review_count,
                (SELECT COUNT(*) FROM doulists)                        AS doulist_count
            """
        ).fetchone()

    if mismatch_rows:
        print(f"[ERROR] 发现统计不一致记录：{mismatch_rows}", file=sys.stderr)
        return 1

    print("=== PostgreSQL 示例数据入库完成 ===")
    print(f"  本次新增短评数 : {inserted_reviews}")
    print(f"  本次新增片单数 : {inserted_doulists}")
    print(f"  库内电影总数   : {summary['movie_count']}")
    print(f"  库内图书总数   : {summary['book_count']}")
    print(f"  库内标签总数   : {summary['tag_count']}")
    print(f"  库内种子用户数 : {summary['seed_user_count']}")
    print(f"  库内短评总数   : {summary['review_count']}")
    print(f"  库内片单总数   : {summary['doulist_count']}")
    print("  [校验通过] 所有作品的 rating_count / rating_sum / avg_rating 均与 reviews 实时聚合完全一致！")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
