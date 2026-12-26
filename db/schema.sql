-- =============================================================================
-- 基于 PostgreSQL 16 的“新豆瓣”影视图书评分与兴趣社区系统建表脚本
-- =============================================================================

CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- -----------------------------------------------------------------------------
-- 1. 用户与会话表
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS users (
    id            BIGSERIAL PRIMARY KEY,
    username      VARCHAR(50)  NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    nickname      VARCHAR(50)  NOT NULL,
    bio           TEXT         NOT NULL DEFAULT '',
    is_seed       BOOLEAN      NOT NULL DEFAULT FALSE,
    created_at    TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_users_username_len CHECK (char_length(trim(username)) >= 2),
    CONSTRAINT chk_users_nickname_len CHECK (char_length(trim(nickname)) >= 1)
);

CREATE TABLE IF NOT EXISTS user_sessions (
    token      VARCHAR(128) PRIMARY KEY,
    user_id    BIGINT       NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ  NOT NULL,
    CONSTRAINT chk_user_sessions_expiry CHECK (expires_at > created_at)
);

-- -----------------------------------------------------------------------------
-- 2. 作品、标签与多对多关联表
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS works (
    id             BIGSERIAL PRIMARY KEY,
    douban_id      VARCHAR(32),
    work_type      VARCHAR(16)  NOT NULL DEFAULT 'movie',
    title          VARCHAR(200) NOT NULL,
    original_title VARCHAR(200) NOT NULL DEFAULT '',
    release_year   SMALLINT,
    release_date   VARCHAR(32)  NOT NULL DEFAULT '',
    creator        VARCHAR(200) NOT NULL,
    summary        TEXT         NOT NULL DEFAULT '',
    cover_url      TEXT         NOT NULL DEFAULT '',
    douban_rating  NUMERIC(3,1),
    metadata       JSONB        NOT NULL DEFAULT '{}'::jsonb,
    rating_count   INTEGER      NOT NULL DEFAULT 0,
    rating_sum     INTEGER      NOT NULL DEFAULT 0,
    avg_rating     NUMERIC(3,2) GENERATED ALWAYS AS (
        CASE
            WHEN rating_count = 0 THEN 0.00
            ELSE ROUND(rating_sum::numeric / rating_count, 2)
        END
    ) STORED,
    created_at     TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at     TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_works_type_douban_id  UNIQUE (work_type, douban_id),
    CONSTRAINT chk_works_type            CHECK (work_type IN ('movie', 'book', 'music')),
    CONSTRAINT chk_works_title_nonempty  CHECK (char_length(trim(title)) >= 1),
    CONSTRAINT chk_works_creator_nonempty CHECK (char_length(trim(creator)) >= 1),
    CONSTRAINT chk_works_release_year    CHECK (release_year IS NULL OR release_year BETWEEN 1 AND 2100),
    CONSTRAINT chk_works_douban_rating   CHECK (douban_rating IS NULL OR (douban_rating >= 0.0 AND douban_rating <= 10.0)),
    CONSTRAINT chk_works_rating_count    CHECK (rating_count >= 0),
    CONSTRAINT chk_works_rating_sum      CHECK (rating_sum >= 0)
);

CREATE TABLE IF NOT EXISTS tags (
    id         SERIAL PRIMARY KEY,
    name       VARCHAR(50) NOT NULL UNIQUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_tags_name_nonempty CHECK (char_length(trim(name)) >= 1)
);

CREATE TABLE IF NOT EXISTS work_tags (
    work_id BIGINT  NOT NULL REFERENCES works(id) ON DELETE CASCADE,
    tag_id  INTEGER NOT NULL REFERENCES tags(id)  ON DELETE CASCADE,
    PRIMARY KEY (work_id, tag_id)
);

-- -----------------------------------------------------------------------------
-- 3. 用户观影/阅读状态与评分短评表
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS user_work_status (
    user_id    BIGINT      NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    work_id    BIGINT      NOT NULL REFERENCES works(id) ON DELETE CASCADE,
    status     VARCHAR(16) NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (user_id, work_id),
    CONSTRAINT chk_user_work_status CHECK (status IN ('wish', 'doing', 'done'))
);

CREATE TABLE IF NOT EXISTS reviews (
    id         BIGSERIAL PRIMARY KEY,
    user_id    BIGINT      NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    work_id    BIGINT      NOT NULL REFERENCES works(id) ON DELETE CASCADE,
    rating     SMALLINT    NOT NULL,
    content    TEXT        NOT NULL DEFAULT '',
    like_count INTEGER     NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_reviews_user_work   UNIQUE (user_id, work_id),
    CONSTRAINT chk_reviews_rating     CHECK (rating BETWEEN 1 AND 5),
    CONSTRAINT chk_reviews_content    CHECK (char_length(content) <= 2000),
    CONSTRAINT chk_reviews_like_count CHECK (like_count >= 0)
);

CREATE TABLE IF NOT EXISTS review_likes (
    user_id    BIGINT      NOT NULL REFERENCES users(id)   ON DELETE CASCADE,
    review_id  BIGINT      NOT NULL REFERENCES reviews(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (user_id, review_id)
);

-- -----------------------------------------------------------------------------
-- 4. 社区互动：片单/书单（豆列）与用户关注表
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS doulists (
    id          BIGSERIAL PRIMARY KEY,
    user_id     BIGINT       NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title       VARCHAR(100) NOT NULL,
    description TEXT         NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at  TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_doulists_title_nonempty CHECK (char_length(trim(title)) >= 1)
);

CREATE TABLE IF NOT EXISTS doulist_items (
    doulist_id     BIGINT      NOT NULL REFERENCES doulists(id) ON DELETE CASCADE,
    work_id        BIGINT      NOT NULL REFERENCES works(id)    ON DELETE CASCADE,
    recommendation TEXT        NOT NULL DEFAULT '',
    created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (doulist_id, work_id),
    CONSTRAINT chk_doulist_items_rec_len CHECK (char_length(recommendation) <= 500)
);

CREATE TABLE IF NOT EXISTS user_follows (
    follower_id BIGINT      NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    followee_id BIGINT      NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (follower_id, followee_id),
    CONSTRAINT chk_no_self_follow CHECK (follower_id <> followee_id)
);

-- -----------------------------------------------------------------------------
-- 5. 常用查询与性能优化索引
-- -----------------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS idx_user_sessions_user_id    ON user_sessions (user_id);
CREATE INDEX IF NOT EXISTS idx_user_sessions_expires_at ON user_sessions (expires_at);

-- 作品名称与导演/作者的三元组 GIN 索引（加速 ILIKE '%关键词%' 子串模糊搜索）
CREATE INDEX IF NOT EXISTS idx_works_title_trgm       ON works USING GIN (title gin_trgm_ops);
CREATE INDEX IF NOT EXISTS idx_works_creator_trgm     ON works USING GIN (creator gin_trgm_ops);
CREATE INDEX IF NOT EXISTS idx_works_leaderboard      ON works (avg_rating DESC, rating_count DESC, id ASC);
CREATE INDEX IF NOT EXISTS idx_works_type_leaderboard ON works (work_type, avg_rating DESC, rating_count DESC);
CREATE INDEX IF NOT EXISTS idx_works_release_year     ON works (release_year DESC);
CREATE INDEX IF NOT EXISTS idx_works_metadata_gin     ON works USING GIN (metadata);

-- 标签反查作品
CREATE INDEX IF NOT EXISTS idx_work_tags_tag_work ON work_tags (tag_id, work_id);

-- 状态查询
CREATE INDEX IF NOT EXISTS idx_user_work_status_user_time   ON user_work_status (user_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_user_work_status_work_status ON user_work_status (work_id, status);

-- 评分、短评与星级统计索引
CREATE INDEX IF NOT EXISTS idx_reviews_work_created ON reviews (work_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_reviews_work_likes   ON reviews (work_id, like_count DESC, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_reviews_work_rating  ON reviews (work_id, rating);
CREATE INDEX IF NOT EXISTS idx_reviews_user_created ON reviews (user_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_review_likes_review_id ON review_likes (review_id);

-- 片单与关注动态索引
CREATE INDEX IF NOT EXISTS idx_doulists_user_created       ON doulists (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_doulist_items_work_id       ON doulist_items (work_id);
CREATE INDEX IF NOT EXISTS idx_doulist_items_doulist_time  ON doulist_items (doulist_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_user_follows_followee       ON user_follows (followee_id, created_at DESC);

-- -----------------------------------------------------------------------------
-- 6. 触发器函数与触发器（保证时间戳与冗余统计字段强一致）
-- -----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fn_set_updated_at()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_works_updated_at ON works;
CREATE TRIGGER trg_works_updated_at
    BEFORE UPDATE ON works
    FOR EACH ROW
    EXECUTE FUNCTION fn_set_updated_at();

DROP TRIGGER IF EXISTS trg_user_work_status_updated_at ON user_work_status;
CREATE TRIGGER trg_user_work_status_updated_at
    BEFORE UPDATE ON user_work_status
    FOR EACH ROW
    EXECUTE FUNCTION fn_set_updated_at();

DROP TRIGGER IF EXISTS trg_reviews_updated_at ON reviews;
CREATE TRIGGER trg_reviews_updated_at
    BEFORE UPDATE ON reviews
    FOR EACH ROW
    EXECUTE FUNCTION fn_set_updated_at();

DROP TRIGGER IF EXISTS trg_doulists_updated_at ON doulists;
CREATE TRIGGER trg_doulists_updated_at
    BEFORE UPDATE ON doulists
    FOR EACH ROW
    EXECUTE FUNCTION fn_set_updated_at();

-- 同步作品评分人数与评分总和（avg_rating 由 GENERATED 列自动重算）
CREATE OR REPLACE FUNCTION fn_sync_work_rating_stats()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        UPDATE works
        SET rating_count = rating_count + 1,
            rating_sum   = rating_sum + NEW.rating
        WHERE id = NEW.work_id;
        RETURN NEW;
    ELSIF TG_OP = 'DELETE' THEN
        UPDATE works
        SET rating_count = GREATEST(rating_count - 1, 0),
            rating_sum   = GREATEST(rating_sum - OLD.rating, 0)
        WHERE id = OLD.work_id;
        RETURN OLD;
    ELSIF TG_OP = 'UPDATE' THEN
        IF OLD.work_id = NEW.work_id THEN
            IF OLD.rating <> NEW.rating THEN
                UPDATE works
                SET rating_sum = GREATEST(rating_sum + (NEW.rating - OLD.rating), 0)
                WHERE id = NEW.work_id;
            END IF;
        ELSE
            UPDATE works
            SET rating_count = GREATEST(rating_count - 1, 0),
                rating_sum   = GREATEST(rating_sum - OLD.rating, 0)
            WHERE id = OLD.work_id;

            UPDATE works
            SET rating_count = rating_count + 1,
                rating_sum   = rating_sum + NEW.rating
            WHERE id = NEW.work_id;
        END IF;
        RETURN NEW;
    END IF;
    RETURN NULL;
END;
$$;

DROP TRIGGER IF EXISTS trg_reviews_sync_work_stats ON reviews;
CREATE TRIGGER trg_reviews_sync_work_stats
    AFTER INSERT OR UPDATE OF rating, work_id OR DELETE ON reviews
    FOR EACH ROW
    EXECUTE FUNCTION fn_sync_work_rating_stats();

CREATE OR REPLACE FUNCTION fn_reset_work_rating_stats()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    UPDATE works SET rating_count = 0, rating_sum = 0;
    RETURN NULL;
END;
$$;

DROP TRIGGER IF EXISTS trg_reviews_truncate_reset ON reviews;
CREATE TRIGGER trg_reviews_truncate_reset
    AFTER TRUNCATE ON reviews
    FOR EACH STATEMENT
    EXECUTE FUNCTION fn_reset_work_rating_stats();

-- 同步短评点赞总数
CREATE OR REPLACE FUNCTION fn_sync_review_like_count()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        UPDATE reviews
        SET like_count = like_count + 1
        WHERE id = NEW.review_id;
        RETURN NEW;
    ELSIF TG_OP = 'DELETE' THEN
        UPDATE reviews
        SET like_count = GREATEST(like_count - 1, 0)
        WHERE id = OLD.review_id;
        RETURN OLD;
    END IF;
    RETURN NULL;
END;
$$;

DROP TRIGGER IF EXISTS trg_review_likes_sync_count ON review_likes;
CREATE TRIGGER trg_review_likes_sync_count
    AFTER INSERT OR DELETE ON review_likes
    FOR EACH ROW
    EXECUTE FUNCTION fn_sync_review_like_count();

-- -----------------------------------------------------------------------------
-- 7. 统计与榜单视图
-- -----------------------------------------------------------------------------
CREATE OR REPLACE VIEW v_work_rating_distribution AS
SELECT
    w.id AS work_id,
    w.rating_count AS total_ratings,
    w.avg_rating,
    COUNT(r.id) FILTER (WHERE r.rating = 5)::INTEGER AS star_5,
    COUNT(r.id) FILTER (WHERE r.rating = 4)::INTEGER AS star_4,
    COUNT(r.id) FILTER (WHERE r.rating = 3)::INTEGER AS star_3,
    COUNT(r.id) FILTER (WHERE r.rating = 2)::INTEGER AS star_2,
    COUNT(r.id) FILTER (WHERE r.rating = 1)::INTEGER AS star_1
FROM works w
LEFT JOIN reviews r ON r.work_id = w.id
GROUP BY w.id, w.rating_count, w.avg_rating;

CREATE OR REPLACE VIEW v_work_leaderboard AS
SELECT
    w.id,
    w.douban_id,
    w.work_type,
    w.title,
    w.original_title,
    w.release_year,
    w.release_date,
    w.creator,
    w.cover_url,
    w.douban_rating,
    w.rating_count,
    w.avg_rating,
    RANK() OVER (ORDER BY w.avg_rating DESC, w.rating_count DESC, w.id ASC) AS overall_rank,
    RANK() OVER (PARTITION BY w.work_type ORDER BY w.avg_rating DESC, w.rating_count DESC, w.id ASC) AS category_rank
FROM works w;
