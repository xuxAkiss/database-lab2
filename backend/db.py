from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
from fastapi import HTTPException, status
from psycopg import errors as pg_errors
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from backend.config import get_settings

_pool: ConnectionPool | None = None


def init_pool() -> ConnectionPool:
    global _pool
    if _pool is None:
        settings = get_settings()
        _pool = ConnectionPool(
            conninfo=settings.database_url,
            min_size=1,
            max_size=10,
            open=True,
            kwargs={"row_factory": dict_row},
        )
    return _pool


def close_pool() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


def get_pool() -> ConnectionPool:
    if _pool is None:
        return init_pool()
    return _pool


@contextmanager
def get_conn() -> Iterator[psycopg.Connection]:
    pool = get_pool()
    with pool.connection() as conn:
        yield conn


def handle_pg_error(exc: psycopg.Error) -> HTTPException:
    """将 PostgreSQL 约束异常映射为语义化 HTTP 错误。"""
    constraint = getattr(getattr(exc, "diag", None), "constraint_name", "") or ""
    sqlstate = getattr(exc, "sqlstate", "") or ""

    if isinstance(exc, pg_errors.UniqueViolation) or sqlstate == "23505":
        mapping = {
            "users_username_key": "该用户名已被注册",
            "uq_reviews_user_work": "同一用户对同一作品只能打分与评价一次，请直接修改原评论",
            "review_likes_pkey": "您已经点赞过该短评，不能重复点赞",
            "user_follows_pkey": "您已经关注过该用户，不能重复关注",
            "doulist_items_pkey": "该作品已在当前片单/书单中",
        }
        detail = mapping.get(constraint, f"违反唯一约束（{constraint or 'unique_violation'}）")
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)

    if isinstance(exc, pg_errors.CheckViolation) or sqlstate == "23514":
        mapping = {
            "chk_no_self_follow": "不能关注自己",
            "chk_reviews_rating": "评分必须在 1 到 5 之间",
            "chk_user_work_status": "状态值必须为 wish（想看）、doing（在看）或 done（看过）",
            "chk_users_username_len": "用户名去除空白后至少需要 2 个字符",
            "chk_users_nickname_len": "昵称不能为空",
            "chk_doulists_title_nonempty": "片单/书单名称不能为空",
        }
        detail = mapping.get(constraint, f"数据不符合约束条件（{constraint or 'check_violation'}）")
        return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)

    if isinstance(exc, pg_errors.ForeignKeyViolation) or sqlstate == "23503":
        return HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="关联的资源不存在或已被删除",
        )

    if isinstance(exc, pg_errors.NotNullViolation) or sqlstate == "23502":
        return HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="存在必填字段为空",
        )

    return HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail=f"数据库操作失败: {exc}",
    )
