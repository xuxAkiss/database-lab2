#!/usr/bin/env python3
"""
数据清洗脚本：
将 data/raw_works.json 清洗去重后输出为：
1. data/cleaned_works.json（供 Python 入库脚本使用）
2. data/seed_data.sql（可直接在 PostgreSQL 执行的幂等 SQL 示例数据脚本）
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
RAW_PATH = DATA_DIR / "raw_works.json"
CLEAN_JSON_PATH = DATA_DIR / "cleaned_works.json"
SEED_SQL_PATH = DATA_DIR / "seed_data.sql"

# 预计算的不可登录占位密码哈希（仅供初始种子评论账号使用）
SEED_PASSWORD_HASH = "scrypt$seed_placeholder$00000000000000000000000000000000"


def normalize_str(val: Any, max_len: int | None = None) -> str:
    if val is None:
        return ""
    s = str(val)
    # 去除控制字符并折叠空白符
    s = re.sub(r"[\x00-\x1f\x7f]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    if max_len is not None and len(s) > max_len:
        s = s[:max_len].strip()
    return s


def make_seed_username(author_name: str) -> str:
    digest = hashlib.sha1(author_name.encode("utf-8")).hexdigest()[:10]
    return f"seed_{digest}"


def normalize_timestamp(raw_date: str) -> str:
    s = normalize_str(raw_date)
    if re.match(r"^\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}$", s):
        return f"{s.replace(' ', 'T')}+08:00"
    if re.match(r"^\d{4}-\d{2}-\d{2}$", s):
        return f"{s}T12:00:00+08:00"
    return "2025-01-01T12:00:00+08:00"


def sql_literal(val: Any) -> str:
    if val is None:
        return "NULL"
    if isinstance(val, bool):
        return "TRUE" if val else "FALSE"
    if isinstance(val, (int, float)):
        return str(val)
    escaped = str(val).replace("'", "''")
    return f"'{escaped}'"


def clean_dataset(raw_items: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, int]]:
    seen_works: set[tuple[str, str]] = set()
    cleaned_works: list[dict[str, Any]] = []
    seed_users_map: dict[str, dict[str, Any]] = {}

    stats = {
        "raw_works": len(raw_items),
        "dropped_duplicate_works": 0,
        "dropped_invalid_works": 0,
        "dropped_invalid_reviews": 0,
        "movies": 0,
        "books": 0,
        "total_tags": 0,
        "total_reviews": 0,
    }
    unique_tags: set[str] = set()

    for raw in raw_items:
        work_type = normalize_str(raw.get("work_type") or "movie").lower()
        if work_type not in ("movie", "book", "music"):
            stats["dropped_invalid_works"] += 1
            continue

        douban_id = normalize_str(raw.get("douban_id"), 32)
        title = normalize_str(raw.get("title"), 200)
        if not douban_id or not title:
            stats["dropped_invalid_works"] += 1
            continue

        key = (work_type, douban_id)
        if key in seen_works:
            stats["dropped_duplicate_works"] += 1
            continue
        seen_works.add(key)

        creator = normalize_str(raw.get("creator"), 200)
        if not creator:
            creator = "未知导演" if work_type == "movie" else "佚名"

        year_val = raw.get("release_year")
        release_year: int | None = None
        if year_val is not None and str(year_val).strip():
            m = re.search(r"(\d{4})", str(year_val))
            if m:
                y = int(m.group(1))
                if 1 <= y <= 2100:
                    release_year = y

        douban_rating: float | None = None
        dr_val = raw.get("douban_rating")
        if dr_val is not None:
            try:
                f = round(float(dr_val), 1)
                if 0.0 <= f <= 10.0:
                    douban_rating = f
            except (TypeError, ValueError):
                douban_rating = None

        raw_tags = raw.get("tags") or []
        tags: list[str] = []
        seen_tags: set[str] = set()
        for t in raw_tags:
            t_clean = normalize_str(t, 50)
            if t_clean and t_clean not in seen_tags:
                seen_tags.add(t_clean)
                tags.append(t_clean)
                unique_tags.add(t_clean)
        if not tags:
            fallback = "电影" if work_type == "movie" else "图书"
            tags.append(fallback)
            unique_tags.add(fallback)

        metadata = raw.get("metadata") if isinstance(raw.get("metadata"), dict) else {}
        clean_meta: dict[str, Any] = {}
        for mk, mv in metadata.items():
            k_str = normalize_str(mk, 50)
            if isinstance(mv, list):
                clean_meta[k_str] = [normalize_str(x, 100) for x in mv if normalize_str(x, 100)]
            else:
                v_str = normalize_str(mv, 300)
                if v_str:
                    clean_meta[k_str] = v_str

        cleaned_reviews: list[dict[str, Any]] = []
        seen_reviewers_for_work: set[str] = set()
        for rev in raw.get("reviews") or []:
            try:
                rating = int(rev.get("rating"))
            except (TypeError, ValueError):
                stats["dropped_invalid_reviews"] += 1
                continue
            if not (1 <= rating <= 5):
                stats["dropped_invalid_reviews"] += 1
                continue

            content = normalize_str(rev.get("content"), 2000)
            if not content:
                stats["dropped_invalid_reviews"] += 1
                continue

            author = normalize_str(rev.get("author_name"), 50) or "豆瓣网友"
            username = make_seed_username(author)
            if username in seen_reviewers_for_work:
                # 防止同一作品内同作者重复触发 (user_id, work_id) 唯一约束
                username = make_seed_username(f"{author}_{len(seen_reviewers_for_work)}")
            seen_reviewers_for_work.add(username)

            if username not in seed_users_map:
                seed_users_map[username] = {
                    "username": username,
                    "nickname": author,
                    "bio": "豆瓣公开示例短评同步用户",
                    "is_seed": True,
                }

            cleaned_reviews.append(
                {
                    "username": username,
                    "rating": rating,
                    "content": content,
                    "created_at": normalize_timestamp(rev.get("comment_date", "")),
                }
            )

        cleaned_works.append(
            {
                "douban_id": douban_id,
                "work_type": work_type,
                "title": title,
                "original_title": normalize_str(raw.get("original_title"), 200),
                "release_year": release_year,
                "release_date": normalize_str(raw.get("release_date"), 32),
                "creator": creator,
                "summary": normalize_str(raw.get("summary")),
                "cover_url": normalize_str(raw.get("cover_url")),
                "douban_rating": douban_rating,
                "metadata": clean_meta,
                "tags": tags,
                "reviews": cleaned_reviews,
            }
        )
        if work_type == "movie":
            stats["movies"] += 1
        elif work_type == "book":
            stats["books"] += 1
        stats["total_reviews"] += len(cleaned_reviews)

    stats["total_tags"] = len(unique_tags)
    stats["seed_users"] = len(seed_users_map)

    payload = {
        "users": list(seed_users_map.values()),
        "tags": sorted(unique_tags),
        "works": cleaned_works,
    }
    return payload, stats


def render_seed_sql(payload: dict[str, Any]) -> str:
    lines: list[str] = [
        "-- =============================================================================",
        "-- 新豆瓣系统清洗后示例数据（幂等 SQL 导入脚本，需在 db/schema.sql 之后执行）",
        "-- =============================================================================",
        "BEGIN;",
        "",
        "-- 1. 初始种子用户（来自公开短评作者，仅作展示数据）",
    ]

    for u in payload["users"]:
        lines.append(
            "INSERT INTO users (username, password_hash, nickname, bio, is_seed) "
            f"VALUES ({sql_literal(u['username'])}, {sql_literal(SEED_PASSWORD_HASH)}, "
            f"{sql_literal(u['nickname'])}, {sql_literal(u['bio'])}, TRUE) "
            "ON CONFLICT (username) DO NOTHING;"
        )

    lines.extend(["", "-- 2. 标签字典"])
    for t in payload["tags"]:
        lines.append(
            f"INSERT INTO tags (name) VALUES ({sql_literal(t)}) ON CONFLICT (name) DO NOTHING;"
        )

    lines.extend(["", "-- 3. 作品基本信息"])
    for w in payload["works"]:
        meta_json = json.dumps(w["metadata"], ensure_ascii=False)
        lines.append(
            "INSERT INTO works (douban_id, work_type, title, original_title, release_year, "
            "release_date, creator, summary, cover_url, douban_rating, metadata) VALUES ("
            f"{sql_literal(w['douban_id'])}, {sql_literal(w['work_type'])}, "
            f"{sql_literal(w['title'])}, {sql_literal(w['original_title'])}, "
            f"{sql_literal(w['release_year'])}, {sql_literal(w['release_date'])}, "
            f"{sql_literal(w['creator'])}, {sql_literal(w['summary'])}, "
            f"{sql_literal(w['cover_url'])}, {sql_literal(w['douban_rating'])}, "
            f"{sql_literal(meta_json)}::jsonb) "
            "ON CONFLICT (work_type, douban_id) DO UPDATE SET "
            "title = EXCLUDED.title, original_title = EXCLUDED.original_title, "
            "release_year = EXCLUDED.release_year, release_date = EXCLUDED.release_date, "
            "creator = EXCLUDED.creator, summary = EXCLUDED.summary, "
            "cover_url = EXCLUDED.cover_url, douban_rating = EXCLUDED.douban_rating, "
            "metadata = EXCLUDED.metadata;"
        )

    lines.extend(["", "-- 4. 作品-标签关联"])
    for w in payload["works"]:
        for t in w["tags"]:
            lines.append(
                "INSERT INTO work_tags (work_id, tag_id) "
                "SELECT w.id, t.id FROM works w, tags t "
                f"WHERE w.work_type = {sql_literal(w['work_type'])} "
                f"AND w.douban_id = {sql_literal(w['douban_id'])} "
                f"AND t.name = {sql_literal(t)} "
                "ON CONFLICT (work_id, tag_id) DO NOTHING;"
            )

    lines.extend(["", "-- 5. 示例短评与状态标记（插入 reviews 会自动触发更新 works 统计字段）"])
    for w in payload["works"]:
        for rev in w["reviews"]:
            lines.append(
                "INSERT INTO reviews (user_id, work_id, rating, content, created_at, updated_at) "
                "SELECT u.id, w.id, "
                f"{sql_literal(rev['rating'])}, {sql_literal(rev['content'])}, "
                f"{sql_literal(rev['created_at'])}::timestamptz, {sql_literal(rev['created_at'])}::timestamptz "
                "FROM users u, works w "
                f"WHERE u.username = {sql_literal(rev['username'])} "
                f"AND w.work_type = {sql_literal(w['work_type'])} "
                f"AND w.douban_id = {sql_literal(w['douban_id'])} "
                "ON CONFLICT (user_id, work_id) DO NOTHING;"
            )
            lines.append(
                "INSERT INTO user_work_status (user_id, work_id, status) "
                "SELECT u.id, w.id, 'done' FROM users u, works w "
                f"WHERE u.username = {sql_literal(rev['username'])} "
                f"AND w.work_type = {sql_literal(w['work_type'])} "
                f"AND w.douban_id = {sql_literal(w['douban_id'])} "
                "ON CONFLICT (user_id, work_id) DO NOTHING;"
            )

    lines.extend(["", "COMMIT;", ""])
    return "\n".join(lines)


def main() -> int:
    if not RAW_PATH.exists():
        raise FileNotFoundError(f"未找到原始抓取文件：{RAW_PATH}，请先运行 scripts/crawl_douban.py")

    raw_items = json.loads(RAW_PATH.read_text(encoding="utf-8"))
    payload, stats = clean_dataset(raw_items)

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    CLEAN_JSON_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    SEED_SQL_PATH.write_text(render_seed_sql(payload), encoding="utf-8")

    print("=== 数据清洗统计 ===")
    for k, v in stats.items():
        print(f"  {k}: {v}")
    print(f"已输出 JSON：{CLEAN_JSON_PATH}")
    print(f"已输出 SQL ：{SEED_SQL_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
