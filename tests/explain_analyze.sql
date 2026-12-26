-- 验证核心查询与索引使用情况（可在数据导入后使用 psql 执行）
SET enable_seqscan = OFF;

-- 1. 作品名称三元组模糊搜索（GIN pg_trgm 索引）
EXPLAIN (ANALYZE, BUFFERS)
SELECT id, title, work_type, avg_rating, rating_count
FROM works
WHERE title ILIKE '%霸王%';

-- 2. 按标签筛选作品（work_tags + tags 索引关联）
EXPLAIN (ANALYZE, BUFFERS)
SELECT w.id, w.title, w.avg_rating
FROM works w
JOIN work_tags wt ON wt.work_id = w.id
JOIN tags t ON t.id = wt.tag_id
WHERE t.name = '剧情'
ORDER BY w.avg_rating DESC
LIMIT 20;

-- 3. 高分榜单排序（复合索引 idx_works_leaderboard）
EXPLAIN (ANALYZE, BUFFERS)
SELECT id, title, avg_rating, rating_count
FROM works
ORDER BY avg_rating DESC, rating_count DESC, id ASC
LIMIT 20;

-- 4. 作品星级分布统计（Index-Only / Index Scan on idx_reviews_work_rating）
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) FILTER (WHERE rating = 5) AS star_5,
    COUNT(*) FILTER (WHERE rating = 4) AS star_4,
    COUNT(*) FILTER (WHERE rating = 3) AS star_3,
    COUNT(*) FILTER (WHERE rating = 2) AS star_2,
    COUNT(*) FILTER (WHERE rating = 1) AS star_1
FROM reviews
WHERE work_id = 1;

SET enable_seqscan = ON;
