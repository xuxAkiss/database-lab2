from __future__ import annotations

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Query, status

from backend.config import get_settings
from backend.db import get_conn, handle_pg_error
from backend.deps import get_current_user, get_optional_user
from backend.schemas import LoginRequest, RegisterRequest
from backend.security import generate_token, hash_password, verify_password

router = APIRouter(prefix="/api", tags=["auth-and-users"])


@router.post("/auth/register", status_code=status.HTTP_201_CREATED)
def register(req: RegisterRequest):
    username = req.username.strip()
    nickname = req.nickname.strip()
    bio = req.bio.strip()
    pwd_hash = hash_password(req.password)
    token = generate_token()
    ttl_days = get_settings().session_ttl_days

    try:
        with get_conn() as conn:
            with conn.transaction():
                user = conn.execute(
                    """
                    INSERT INTO users (username, password_hash, nickname, bio, is_seed)
                    VALUES (%s, %s, %s, %s, FALSE)
                    RETURNING id, username, nickname, bio, is_seed, created_at
                    """,
                    (username, pwd_hash, nickname, bio),
                ).fetchone()
                conn.execute(
                    """
                    INSERT INTO user_sessions (token, user_id, expires_at)
                    VALUES (%s, %s, NOW() + MAKE_INTERVAL(days => %s))
                    """,
                    (token, user["id"], ttl_days),
                )
    except psycopg.Error as exc:
        raise handle_pg_error(exc) from exc

    return {"token": token, "user": user}


@router.post("/auth/login")
def login(req: LoginRequest):
    username = req.username.strip()
    token = generate_token()
    ttl_days = get_settings().session_ttl_days

    with get_conn() as conn:
        user_row = conn.execute(
            """
            SELECT id, username, password_hash, nickname, bio, is_seed, created_at
            FROM users
            WHERE username = %s
            """,
            (username,),
        ).fetchone()

        if (
            user_row is None
            or user_row["is_seed"]
            or not verify_password(req.password, user_row["password_hash"])
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="用户名或密码错误",
            )

        with conn.transaction():
            conn.execute(
                """
                INSERT INTO user_sessions (token, user_id, expires_at)
                VALUES (%s, %s, NOW() + MAKE_INTERVAL(days => %s))
                """,
                (token, user_row["id"], ttl_days),
            )

    user_info = {
        "id": user_row["id"],
        "username": user_row["username"],
        "nickname": user_row["nickname"],
        "bio": user_row["bio"],
        "is_seed": user_row["is_seed"],
        "created_at": user_row["created_at"],
    }
    return {"token": token, "user": user_info}


@router.post("/auth/logout")
def logout(current_user: dict = Depends(get_current_user)):
    with get_conn() as conn:
        with conn.transaction():
            conn.execute(
                "DELETE FROM user_sessions WHERE token = %s",
                (current_user["session_token"],),
            )
    return {"message": "已成功退出登录"}


@router.get("/users/me/profile")
def get_my_profile(current_user: dict = Depends(get_current_user)):
    uid = current_user["id"]
    with get_conn() as conn:
        stats = conn.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM user_follows WHERE follower_id = %s) AS following_count,
                (SELECT COUNT(*) FROM user_follows WHERE followee_id = %s) AS follower_count,
                (SELECT COUNT(*) FROM reviews WHERE user_id = %s)          AS review_count,
                (SELECT COUNT(*) FROM doulists WHERE user_id = %s)         AS doulist_count,
                (SELECT COUNT(*) FROM user_work_status WHERE user_id = %s) AS status_count
            """,
            (uid, uid, uid, uid, uid),
        ).fetchone()

        statuses = conn.execute(
            """
            SELECT
                uws.work_id,
                uws.status,
                uws.updated_at,
                w.title,
                w.work_type,
                w.release_year,
                w.creator,
                w.avg_rating
            FROM user_work_status uws
            JOIN works w ON w.id = uws.work_id
            WHERE uws.user_id = %s
            ORDER BY uws.updated_at DESC
            """,
            (uid,),
        ).fetchall()

        reviews = conn.execute(
            """
            SELECT
                r.id,
                r.work_id,
                r.rating,
                r.content,
                r.like_count,
                r.created_at,
                r.updated_at,
                w.title AS work_title,
                w.work_type
            FROM reviews r
            JOIN works w ON w.id = r.work_id
            WHERE r.user_id = %s
            ORDER BY r.updated_at DESC
            """,
            (uid,),
        ).fetchall()

        doulists = conn.execute(
            """
            SELECT
                d.id,
                d.title,
                d.description,
                d.created_at,
                d.updated_at,
                COUNT(di.work_id)::INTEGER AS item_count
            FROM doulists d
            LEFT JOIN doulist_items di ON di.doulist_id = d.id
            WHERE d.user_id = %s
            GROUP BY d.id
            ORDER BY d.updated_at DESC
            """,
            (uid,),
        ).fetchall()

    return {
        "user": {
            "id": current_user["id"],
            "username": current_user["username"],
            "nickname": current_user["nickname"],
            "bio": current_user["bio"],
            "created_at": current_user["created_at"],
        },
        "stats": stats,
        "statuses": statuses,
        "reviews": reviews,
        "doulists": doulists,
    }


@router.get("/users")
def list_users(
    q: str = Query(default="", max_length=50),
    include_seed: bool = Query(default=True),
    limit: int = Query(default=40, ge=1, le=100),
    current_user: dict | None = Depends(get_optional_user),
):
    viewer_id = current_user["id"] if current_user else -1
    conditions = []
    params: list = [viewer_id]

    if not include_seed:
        conditions.append("u.is_seed = FALSE")
    if q.strip():
        like_pat = f"%{q.strip()}%"
        conditions.append("(u.username ILIKE %s OR u.nickname ILIKE %s)")
        params.extend([like_pat, like_pat])

    where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    params.append(limit)

    with get_conn() as conn:
        rows = conn.execute(
            f"""
            SELECT
                u.id,
                u.username,
                u.nickname,
                u.bio,
                u.is_seed,
                u.created_at,
                (SELECT COUNT(*)::INTEGER FROM reviews r WHERE r.user_id = u.id) AS review_count,
                (SELECT COUNT(*)::INTEGER FROM doulists d WHERE d.user_id = u.id) AS doulist_count,
                (SELECT COUNT(*)::INTEGER FROM user_follows f WHERE f.followee_id = u.id) AS follower_count,
                (SELECT COUNT(*)::INTEGER FROM user_follows f WHERE f.follower_id = u.id) AS following_count,
                EXISTS (
                    SELECT 1 FROM user_follows f
                    WHERE f.follower_id = %s AND f.followee_id = u.id
                ) AS is_following
            FROM users u
            {where_sql}
            ORDER BY u.is_seed ASC, doulist_count DESC, review_count DESC, u.id DESC
            LIMIT %s
            """,
            params,
        ).fetchall()
    return {"items": rows}


@router.get("/users/{user_id}")
def get_user_profile(
    user_id: int,
    current_user: dict | None = Depends(get_optional_user),
):
    viewer_id = current_user["id"] if current_user else -1
    with get_conn() as conn:
        user = conn.execute(
            """
            SELECT
                u.id,
                u.username,
                u.nickname,
                u.bio,
                u.is_seed,
                u.created_at,
                (SELECT COUNT(*)::INTEGER FROM user_follows WHERE follower_id = u.id) AS following_count,
                (SELECT COUNT(*)::INTEGER FROM user_follows WHERE followee_id = u.id) AS follower_count,
                EXISTS (
                    SELECT 1 FROM user_follows
                    WHERE follower_id = %s AND followee_id = u.id
                ) AS is_following
            FROM users u
            WHERE u.id = %s
            """,
            (viewer_id, user_id),
        ).fetchone()
        if user is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="用户不存在")

        reviews = conn.execute(
            """
            SELECT
                r.id, r.work_id, r.rating, r.content, r.like_count, r.created_at,
                w.title AS work_title, w.work_type
            FROM reviews r
            JOIN works w ON w.id = r.work_id
            WHERE r.user_id = %s
            ORDER BY r.created_at DESC
            LIMIT 20
            """,
            (user_id,),
        ).fetchall()

        doulists = conn.execute(
            """
            SELECT
                d.id, d.title, d.description, d.created_at,
                COUNT(di.work_id)::INTEGER AS item_count
            FROM doulists d
            LEFT JOIN doulist_items di ON di.doulist_id = d.id
            WHERE d.user_id = %s
            GROUP BY d.id
            ORDER BY d.created_at DESC
            """,
            (user_id,),
        ).fetchall()

    return {"user": user, "reviews": reviews, "doulists": doulists}
