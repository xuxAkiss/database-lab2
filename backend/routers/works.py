from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
import psycopg

from backend.db import get_conn, handle_pg_error
from backend.deps import get_current_user, get_optional_user
from backend.schemas import StatusUpdateRequest

router = APIRouter(prefix="/api", tags=["works"])

SORT_EXPRESSIONS = {
    "rating": "w.avg_rating DESC, w.rating_count DESC, w.id ASC",
    "year": "w.release_year DESC NULLS LAST, w.avg_rating DESC, w.id ASC",
    "popular": "w.rating_count DESC, w.avg_rating DESC, w.id ASC",
    "latest": "w.created_at DESC, w.id DESC",
}


@router.get("/tags")
def list_tags():
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT t.id, t.name, COUNT(wt.work_id)::INTEGER AS work_count
            FROM tags t
            JOIN work_tags wt ON wt.tag_id = t.id
            GROUP BY t.id, t.name
            ORDER BY work_count DESC, t.name ASC
            """
        ).fetchall()
    return {"items": rows}


@router.get("/works")
def list_works(
    q: str = Query(default="", max_length=100),
    tag: str = Query(default="", max_length=50),
    work_type: str = Query(default="", max_length=16),
    sort: str = Query(default="rating"),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    order_by = SORT_EXPRESSIONS.get(sort, SORT_EXPRESSIONS["rating"])
    conditions: list[str] = []
    params: list = []

    if q.strip():
        pat = f"%{q.strip()}%"
        conditions.append("(w.title ILIKE %s OR w.original_title ILIKE %s OR w.creator ILIKE %s)")
        params.extend([pat, pat, pat])

    if tag.strip():
        conditions.append(
            """
            EXISTS (
                SELECT 1
                FROM work_tags wt_f
                JOIN tags t_f ON t_f.id = wt_f.tag_id
                WHERE wt_f.work_id = w.id AND t_f.name = %s
            )
            """
        )
        params.append(tag.strip())

    if work_type.strip() in ("movie", "book", "music"):
        conditions.append("w.work_type = %s")
        params.append(work_type.strip())

    where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    with get_conn() as conn:
        total_row = conn.execute(
            f"SELECT COUNT(*)::INTEGER AS total FROM works w {where_sql}",
            params,
        ).fetchone()

        items = conn.execute(
            f"""
            SELECT
                w.id,
                w.douban_id,
                w.work_type,
                w.title,
                w.original_title,
                w.release_year,
                w.release_date,
                w.creator,
                w.summary,
                w.cover_url,
                w.douban_rating,
                w.metadata,
                w.rating_count,
                w.avg_rating,
                COALESCE(
                    ARRAY_AGG(t.name ORDER BY t.name) FILTER (WHERE t.name IS NOT NULL),
                    '{{}}'
                ) AS tags
            FROM works w
            LEFT JOIN work_tags wt ON wt.work_id = w.id
            LEFT JOIN tags t ON t.id = wt.tag_id
            {where_sql}
            GROUP BY w.id
            ORDER BY {order_by}
            LIMIT %s OFFSET %s
            """,
            [*params, limit, offset],
        ).fetchall()

    return {"total": total_row["total"], "items": items}


@router.get("/works/leaderboard")
def get_leaderboard(
    work_type: str = Query(default="", max_length=16),
    min_ratings: int = Query(default=0, ge=0),
    limit: int = Query(default=30, ge=1, le=100),
):
    conditions = ["lb.rating_count >= %s"]
    params: list = [min_ratings]

    if work_type.strip() in ("movie", "book", "music"):
        conditions.append("lb.work_type = %s")
        params.append(work_type.strip())

    where_sql = f"WHERE {' AND '.join(conditions)}"
    params.append(limit)

    with get_conn() as conn:
        rows = conn.execute(
            f"""
            SELECT
                lb.id,
                lb.douban_id,
                lb.work_type,
                lb.title,
                lb.original_title,
                lb.release_year,
                lb.release_date,
                lb.creator,
                lb.cover_url,
                lb.douban_rating,
                lb.rating_count,
                lb.avg_rating,
                lb.overall_rank,
                lb.category_rank,
                dist.star_5,
                dist.star_4,
                dist.star_3,
                dist.star_2,
                dist.star_1,
                COALESCE(
                    ARRAY_AGG(t.name ORDER BY t.name) FILTER (WHERE t.name IS NOT NULL),
                    '{{}}'
                ) AS tags
            FROM v_work_leaderboard lb
            JOIN v_work_rating_distribution dist ON dist.work_id = lb.id
            LEFT JOIN work_tags wt ON wt.work_id = lb.id
            LEFT JOIN tags t ON t.id = wt.tag_id
            {where_sql}
            GROUP BY
                lb.id, lb.douban_id, lb.work_type, lb.title, lb.original_title,
                lb.release_year, lb.release_date, lb.creator, lb.cover_url,
                lb.douban_rating, lb.rating_count, lb.avg_rating,
                lb.overall_rank, lb.category_rank,
                dist.star_5, dist.star_4, dist.star_3, dist.star_2, dist.star_1
            ORDER BY lb.avg_rating DESC, lb.rating_count DESC, lb.id ASC
            LIMIT %s
            """,
            params,
        ).fetchall()
    return {"items": rows}


@router.get("/works/{work_id}")
def get_work_detail(
    work_id: int,
    current_user: dict | None = Depends(get_optional_user),
):
    viewer_id = current_user["id"] if current_user else -1
    with get_conn() as conn:
        work = conn.execute(
            """
            SELECT
                w.id,
                w.douban_id,
                w.work_type,
                w.title,
                w.original_title,
                w.release_year,
                w.release_date,
                w.creator,
                w.summary,
                w.cover_url,
                w.douban_rating,
                w.metadata,
                w.rating_count,
                w.rating_sum,
                w.avg_rating,
                w.created_at,
                w.updated_at
            FROM works w
            WHERE w.id = %s
            """,
            (work_id,),
        ).fetchone()
        if work is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="作品不存在")

        tags = conn.execute(
            """
            SELECT t.id, t.name
            FROM work_tags wt
            JOIN tags t ON t.id = wt.tag_id
            WHERE wt.work_id = %s
            ORDER BY t.name ASC
            """,
            (work_id,),
        ).fetchall()

        distribution = conn.execute(
            """
            SELECT total_ratings, avg_rating, star_5, star_4, star_3, star_2, star_1
            FROM v_work_rating_distribution
            WHERE work_id = %s
            """,
            (work_id,),
        ).fetchone()

        my_status = None
        my_review = None
        if current_user is not None:
            st_row = conn.execute(
                """
                SELECT status, updated_at
                FROM user_work_status
                WHERE user_id = %s AND work_id = %s
                """,
                (viewer_id, work_id),
            ).fetchone()
            my_status = st_row["status"] if st_row else None

            my_review = conn.execute(
                """
                SELECT id, user_id, work_id, rating, content, like_count, created_at, updated_at
                FROM reviews
                WHERE user_id = %s AND work_id = %s
                """,
                (viewer_id, work_id),
            ).fetchone()

        reviews = conn.execute(
            """
            SELECT
                r.id,
                r.user_id,
                r.work_id,
                r.rating,
                r.content,
                r.like_count,
                r.created_at,
                r.updated_at,
                u.username,
                u.nickname,
                u.is_seed,
                EXISTS (
                    SELECT 1 FROM review_likes rl
                    WHERE rl.review_id = r.id AND rl.user_id = %s
                ) AS is_liked
            FROM reviews r
            JOIN users u ON u.id = r.user_id
            WHERE r.work_id = %s
            ORDER BY r.like_count DESC, r.created_at DESC
            """,
            (viewer_id, work_id),
        ).fetchall()

    return {
        "work": work,
        "tags": [t["name"] for t in tags],
        "distribution": distribution,
        "my_status": my_status,
        "my_review": my_review,
        "reviews": reviews,
    }


@router.put("/works/{work_id}/status")
def set_work_status(
    work_id: int,
    req: StatusUpdateRequest,
    current_user: dict = Depends(get_current_user),
):
    try:
        with get_conn() as conn:
            with conn.transaction():
                row = conn.execute(
                    """
                    INSERT INTO user_work_status (user_id, work_id, status)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (user_id, work_id) DO UPDATE SET
                        status = EXCLUDED.status
                    RETURNING user_id, work_id, status, updated_at
                    """,
                    (current_user["id"], work_id, req.status.strip()),
                ).fetchone()
    except psycopg.Error as exc:
        raise handle_pg_error(exc) from exc

    return {"status_record": row}
