from __future__ import annotations

import psycopg
from fastapi import APIRouter, Depends, HTTPException, status

from backend.db import get_conn, handle_pg_error
from backend.deps import get_current_user
from backend.schemas import ReviewCreateRequest, ReviewUpdateRequest

router = APIRouter(prefix="/api", tags=["reviews"])


@router.post("/works/{work_id}/reviews", status_code=status.HTTP_201_CREATED)
def create_review(
    work_id: int,
    req: ReviewCreateRequest,
    current_user: dict = Depends(get_current_user),
):
    uid = current_user["id"]
    content = req.content.strip()

    try:
        with get_conn() as conn:
            with conn.transaction():
                work_exists = conn.execute(
                    "SELECT id FROM works WHERE id = %s",
                    (work_id,),
                ).fetchone()
                if work_exists is None:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail="作品不存在",
                    )

                review = conn.execute(
                    """
                    INSERT INTO reviews (user_id, work_id, rating, content)
                    VALUES (%s, %s, %s, %s)
                    RETURNING id, user_id, work_id, rating, content, like_count, created_at, updated_at
                    """,
                    (uid, work_id, req.rating, content),
                ).fetchone()

                conn.execute(
                    """
                    INSERT INTO user_work_status (user_id, work_id, status)
                    VALUES (%s, %s, 'done')
                    ON CONFLICT (user_id, work_id) DO NOTHING
                    """,
                    (uid, work_id),
                )

                work_stats = conn.execute(
                    """
                    SELECT rating_count, rating_sum, avg_rating
                    FROM works
                    WHERE id = %s
                    """,
                    (work_id,),
                ).fetchone()
    except psycopg.Error as exc:
        raise handle_pg_error(exc) from exc

    return {"review": review, "work_stats": work_stats}


@router.put("/reviews/{review_id}")
def update_review(
    review_id: int,
    req: ReviewUpdateRequest,
    current_user: dict = Depends(get_current_user),
):
    content = req.content.strip()
    try:
        with get_conn() as conn:
            existing = conn.execute(
                "SELECT id, user_id, work_id FROM reviews WHERE id = %s",
                (review_id,),
            ).fetchone()
            if existing is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="短评不存在")
            if existing["user_id"] != current_user["id"]:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="只能修改自己发表的短评",
                )

            with conn.transaction():
                updated = conn.execute(
                    """
                    UPDATE reviews
                    SET rating = %s, content = %s
                    WHERE id = %s
                    RETURNING id, user_id, work_id, rating, content, like_count, created_at, updated_at
                    """,
                    (req.rating, content, review_id),
                ).fetchone()

                work_stats = conn.execute(
                    """
                    SELECT rating_count, rating_sum, avg_rating
                    FROM works
                    WHERE id = %s
                    """,
                    (existing["work_id"],),
                ).fetchone()
    except psycopg.Error as exc:
        raise handle_pg_error(exc) from exc

    return {"review": updated, "work_stats": work_stats}


@router.delete("/reviews/{review_id}")
def delete_review(
    review_id: int,
    current_user: dict = Depends(get_current_user),
):
    with get_conn() as conn:
        existing = conn.execute(
            "SELECT id, user_id, work_id FROM reviews WHERE id = %s",
            (review_id,),
        ).fetchone()
        if existing is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="短评不存在")
        if existing["user_id"] != current_user["id"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="只能删除自己发表的短评",
            )

        with conn.transaction():
            conn.execute("DELETE FROM reviews WHERE id = %s", (review_id,))
            work_stats = conn.execute(
                """
                SELECT rating_count, rating_sum, avg_rating
                FROM works
                WHERE id = %s
                """,
                (existing["work_id"],),
            ).fetchone()

    return {"message": "短评已删除", "work_stats": work_stats}


@router.post("/reviews/{review_id}/like", status_code=status.HTTP_201_CREATED)
def like_review(
    review_id: int,
    current_user: dict = Depends(get_current_user),
):
    uid = current_user["id"]
    try:
        with get_conn() as conn:
            target = conn.execute(
                "SELECT id, user_id FROM reviews WHERE id = %s",
                (review_id,),
            ).fetchone()
            if target is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="短评不存在")
            if target["user_id"] == uid:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="不能给自己的短评点赞",
                )

            with conn.transaction():
                conn.execute(
                    "INSERT INTO review_likes (user_id, review_id) VALUES (%s, %s)",
                    (uid, review_id),
                )
                row = conn.execute(
                    "SELECT id, like_count FROM reviews WHERE id = %s",
                    (review_id,),
                ).fetchone()
    except psycopg.Error as exc:
        raise handle_pg_error(exc) from exc

    return {"review_id": row["id"], "like_count": row["like_count"], "is_liked": True}


@router.delete("/reviews/{review_id}/like")
def unlike_review(
    review_id: int,
    current_user: dict = Depends(get_current_user),
):
    uid = current_user["id"]
    with get_conn() as conn:
        with conn.transaction():
            deleted = conn.execute(
                """
                DELETE FROM review_likes
                WHERE user_id = %s AND review_id = %s
                RETURNING review_id
                """,
                (uid, review_id),
            ).fetchone()
            if deleted is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="尚未点赞该短评",
                )
            row = conn.execute(
                "SELECT id, like_count FROM reviews WHERE id = %s",
                (review_id,),
            ).fetchone()

    return {"review_id": row["id"], "like_count": row["like_count"], "is_liked": False}
