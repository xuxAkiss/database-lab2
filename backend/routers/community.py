from __future__ import annotations

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Query, status

from backend.db import get_conn, handle_pg_error
from backend.deps import get_current_user, get_optional_user
from backend.schemas import DoulistCreateRequest, DoulistItemAddRequest

router = APIRouter(prefix="/api", tags=["community"])


# -----------------------------------------------------------------------------
# 片单 / 书单（豆列）
# -----------------------------------------------------------------------------
@router.post("/doulists", status_code=status.HTTP_201_CREATED)
def create_doulist(
    req: DoulistCreateRequest,
    current_user: dict = Depends(get_current_user),
):
    try:
        with get_conn() as conn:
            with conn.transaction():
                row = conn.execute(
                    """
                    INSERT INTO doulists (user_id, title, description)
                    VALUES (%s, %s, %s)
                    RETURNING id, user_id, title, description, created_at, updated_at
                    """,
                    (current_user["id"], req.title.strip(), req.description.strip()),
                ).fetchone()
    except psycopg.Error as exc:
        raise handle_pg_error(exc) from exc

    return {"doulist": row}


@router.get("/doulists")
def list_doulists(
    user_id: int | None = Query(default=None, ge=1),
    limit: int = Query(default=50, ge=1, le=100),
):
    conditions = []
    params: list = []
    if user_id is not None:
        conditions.append("d.user_id = %s")
        params.append(user_id)

    where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    params.append(limit)

    with get_conn() as conn:
        rows = conn.execute(
            f"""
            SELECT
                d.id,
                d.user_id,
                d.title,
                d.description,
                d.created_at,
                d.updated_at,
                u.username,
                u.nickname,
                COUNT(di.work_id)::INTEGER AS item_count
            FROM doulists d
            JOIN users u ON u.id = d.user_id
            LEFT JOIN doulist_items di ON di.doulist_id = d.id
            {where_sql}
            GROUP BY d.id, u.username, u.nickname
            ORDER BY d.updated_at DESC, d.id DESC
            LIMIT %s
            """,
            params,
        ).fetchall()
    return {"items": rows}


@router.get("/doulists/{doulist_id}")
def get_doulist_detail(doulist_id: int):
    with get_conn() as conn:
        doulist = conn.execute(
            """
            SELECT
                d.id,
                d.user_id,
                d.title,
                d.description,
                d.created_at,
                d.updated_at,
                u.username,
                u.nickname
            FROM doulists d
            JOIN users u ON u.id = d.user_id
            WHERE d.id = %s
            """,
            (doulist_id,),
        ).fetchone()
        if doulist is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="片单/书单不存在",
            )

        items = conn.execute(
            """
            SELECT
                di.doulist_id,
                di.work_id,
                di.recommendation,
                di.created_at AS added_at,
                w.title,
                w.work_type,
                w.release_year,
                w.creator,
                w.cover_url,
                w.avg_rating,
                w.rating_count
            FROM doulist_items di
            JOIN works w ON w.id = di.work_id
            WHERE di.doulist_id = %s
            ORDER BY di.created_at DESC
            """,
            (doulist_id,),
        ).fetchall()

    return {"doulist": doulist, "items": items}


@router.delete("/doulists/{doulist_id}")
def delete_doulist(
    doulist_id: int,
    current_user: dict = Depends(get_current_user),
):
    with get_conn() as conn:
        existing = conn.execute(
            "SELECT id, user_id FROM doulists WHERE id = %s",
            (doulist_id,),
        ).fetchone()
        if existing is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="片单/书单不存在")
        if existing["user_id"] != current_user["id"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="只能删除自己创建的片单/书单",
            )

        with conn.transaction():
            conn.execute("DELETE FROM doulists WHERE id = %s", (doulist_id,))

    return {"message": "片单/书单已删除"}


@router.post("/doulists/{doulist_id}/items", status_code=status.HTTP_201_CREATED)
def add_doulist_item(
    doulist_id: int,
    req: DoulistItemAddRequest,
    current_user: dict = Depends(get_current_user),
):
    try:
        with get_conn() as conn:
            doulist = conn.execute(
                "SELECT id, user_id FROM doulists WHERE id = %s",
                (doulist_id,),
            ).fetchone()
            if doulist is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="片单/书单不存在")
            if doulist["user_id"] != current_user["id"]:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="只能向自己创建的片单/书单添加作品",
                )

            with conn.transaction():
                item = conn.execute(
                    """
                    INSERT INTO doulist_items (doulist_id, work_id, recommendation)
                    VALUES (%s, %s, %s)
                    RETURNING doulist_id, work_id, recommendation, created_at
                    """,
                    (doulist_id, req.work_id, req.recommendation.strip()),
                ).fetchone()
                conn.execute(
                    "UPDATE doulists SET updated_at = NOW() WHERE id = %s",
                    (doulist_id,),
                )
    except psycopg.Error as exc:
        raise handle_pg_error(exc) from exc

    return {"item": item}


@router.delete("/doulists/{doulist_id}/items/{work_id}")
def remove_doulist_item(
    doulist_id: int,
    work_id: int,
    current_user: dict = Depends(get_current_user),
):
    with get_conn() as conn:
        doulist = conn.execute(
            "SELECT id, user_id FROM doulists WHERE id = %s",
            (doulist_id,),
        ).fetchone()
        if doulist is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="片单/书单不存在")
        if doulist["user_id"] != current_user["id"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="只能编辑自己创建的片单/书单",
            )

        with conn.transaction():
            deleted = conn.execute(
                """
                DELETE FROM doulist_items
                WHERE doulist_id = %s AND work_id = %s
                RETURNING work_id
                """,
                (doulist_id, work_id),
            ).fetchone()
            if deleted is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="该作品不在当前片单/书单中",
                )
            conn.execute(
                "UPDATE doulists SET updated_at = NOW() WHERE id = %s",
                (doulist_id,),
            )

    return {"message": "已从片单/书单移除该作品"}


# -----------------------------------------------------------------------------
# 用户关注与动态流
# -----------------------------------------------------------------------------
@router.post("/users/{user_id}/follow", status_code=status.HTTP_201_CREATED)
def follow_user(
    user_id: int,
    current_user: dict = Depends(get_current_user),
):
    try:
        with get_conn() as conn:
            target = conn.execute(
                "SELECT id, username, nickname FROM users WHERE id = %s",
                (user_id,),
            ).fetchone()
            if target is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="目标用户不存在")

            with conn.transaction():
                conn.execute(
                    """
                    INSERT INTO user_follows (follower_id, followee_id)
                    VALUES (%s, %s)
                    """,
                    (current_user["id"], user_id),
                )
    except psycopg.Error as exc:
        raise handle_pg_error(exc) from exc

    return {"message": f"已关注 {target['nickname']}", "followee_id": user_id}


@router.delete("/users/{user_id}/follow")
def unfollow_user(
    user_id: int,
    current_user: dict = Depends(get_current_user),
):
    with get_conn() as conn:
        with conn.transaction():
            deleted = conn.execute(
                """
                DELETE FROM user_follows
                WHERE follower_id = %s AND followee_id = %s
                RETURNING followee_id
                """,
                (current_user["id"], user_id),
            ).fetchone()
            if deleted is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="尚未关注该用户",
                )
    return {"message": "已取消关注", "followee_id": user_id}


@router.get("/users/{user_id}/following")
def list_following(
    user_id: int,
    current_user: dict | None = Depends(get_optional_user),
):
    viewer_id = current_user["id"] if current_user else -1
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT
                u.id, u.username, u.nickname, u.bio, u.is_seed,
                uf.created_at AS followed_at,
                EXISTS (
                    SELECT 1 FROM user_follows f2
                    WHERE f2.follower_id = %s AND f2.followee_id = u.id
                ) AS is_following
            FROM user_follows uf
            JOIN users u ON u.id = uf.followee_id
            WHERE uf.follower_id = %s
            ORDER BY uf.created_at DESC
            """,
            (viewer_id, user_id),
        ).fetchall()
    return {"items": rows}


@router.get("/users/{user_id}/followers")
def list_followers(
    user_id: int,
    current_user: dict | None = Depends(get_optional_user),
):
    viewer_id = current_user["id"] if current_user else -1
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT
                u.id, u.username, u.nickname, u.bio, u.is_seed,
                uf.created_at AS followed_at,
                EXISTS (
                    SELECT 1 FROM user_follows f2
                    WHERE f2.follower_id = %s AND f2.followee_id = u.id
                ) AS is_following
            FROM user_follows uf
            JOIN users u ON u.id = uf.follower_id
            WHERE uf.followee_id = %s
            ORDER BY uf.created_at DESC
            """,
            (viewer_id, user_id),
        ).fetchall()
    return {"items": rows}


@router.get("/feed")
def get_following_feed(
    limit: int = Query(default=30, ge=1, le=100),
    current_user: dict = Depends(get_current_user),
):
    uid = current_user["id"]
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT
                r.id AS review_id,
                r.rating,
                r.content,
                r.like_count,
                r.created_at,
                r.updated_at,
                u.id AS user_id,
                u.username,
                u.nickname,
                w.id AS work_id,
                w.title AS work_title,
                w.work_type,
                w.release_year,
                w.avg_rating AS work_avg_rating
            FROM user_follows uf
            JOIN reviews r ON r.user_id = uf.followee_id
            JOIN users u ON u.id = r.user_id
            JOIN works w ON w.id = r.work_id
            WHERE uf.follower_id = %s
            ORDER BY r.created_at DESC
            LIMIT %s
            """,
            (uid, limit),
        ).fetchall()
    return {"items": rows}
