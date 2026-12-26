from __future__ import annotations

from tests.conftest import unique_username


def _register_and_headers(client, nickname: str = "测试用户"):
    uname = unique_username()
    resp = client.post(
        "/api/auth/register",
        json={
            "username": uname,
            "password": "pass1234",
            "nickname": nickname,
            "bio": "热爱电影与阅读",
        },
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()
    headers = {"Authorization": f"Bearer {data['token']}"}
    return data["user"], headers, uname


def test_1_seed_data_and_works_query(client):
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    all_works = client.get("/api/works?limit=100")
    assert all_works.status_code == 200
    payload = all_works.json()
    assert payload["total"] >= 20
    work_types = {w["work_type"] for w in payload["items"]}
    assert "movie" in work_types
    assert "book" in work_types

    # 校验作品自带标签与初始评分统计
    sample = payload["items"][0]
    assert len(sample["tags"]) >= 1
    assert sample["rating_count"] >= 1
    assert float(sample["avg_rating"]) > 0


def test_2_auth_register_login_logout_and_profile(client):
    user, headers, uname = _register_and_headers(client, "小林")

    # 重复用户名被拒绝 (409)
    dup = client.post(
        "/api/auth/register",
        json={"username": uname, "password": "pass1234", "nickname": "重复"},
    )
    assert dup.status_code == 409

    # 错误密码登录被拒绝 (401)
    bad_login = client.post(
        "/api/auth/login",
        json={"username": uname, "password": "wrong_password"},
    )
    assert bad_login.status_code == 401

    # 正确登录
    ok_login = client.post(
        "/api/auth/login",
        json={"username": uname, "password": "pass1234"},
    )
    assert ok_login.status_code == 200
    new_headers = {"Authorization": f"Bearer {ok_login.json()['token']}"}

    # 查看个人中心
    prof = client.get("/api/users/me/profile", headers=new_headers)
    assert prof.status_code == 200
    assert prof.json()["user"]["id"] == user["id"]

    # 退出登录后该令牌立即失效
    out = client.post("/api/auth/logout", headers=new_headers)
    assert out.status_code == 200
    after_out = client.get("/api/users/me/profile", headers=new_headers)
    assert after_out.status_code == 401


def test_3_search_tag_filter_and_detail(client):
    tags_resp = client.get("/api/tags")
    assert tags_resp.status_code == 200
    tags = tags_resp.json()["items"]
    assert len(tags) > 0
    first_tag = tags[0]["name"]

    by_tag = client.get("/api/works", params={"tag": first_tag})
    assert by_tag.status_code == 200
    assert by_tag.json()["total"] >= 1
    for item in by_tag.json()["items"]:
        assert first_tag in item["tags"]

    # 关键词模糊搜索
    sample_title = by_tag.json()["items"][0]["title"]
    keyword = sample_title[:2]
    by_kw = client.get("/api/works", params={"q": keyword})
    assert by_kw.status_code == 200
    assert any(w["title"] == sample_title for w in by_kw.json()["items"])

    # 品类筛选
    books = client.get("/api/works", params={"work_type": "book"})
    assert books.status_code == 200
    assert books.json()["total"] >= 1
    assert all(w["work_type"] == "book" for w in books.json()["items"])

    # 详情页字段完整性
    wid = books.json()["items"][0]["id"]
    detail = client.get(f"/api/works/{wid}")
    assert detail.status_code == 200
    d_json = detail.json()
    assert "work" in d_json
    assert "tags" in d_json
    assert "distribution" in d_json
    assert "reviews" in d_json


def test_4_5_6_status_reviews_constraints_and_stats_sync(client):
    u1, h1, _ = _register_and_headers(client, "影迷甲")
    u2, h2, _ = _register_and_headers(client, "影迷乙")

    works = client.get("/api/works?limit=5").json()["items"]
    wid = works[0]["id"]

    # 标记状态
    st_bad = client.put(f"/api/works/{wid}/status", json={"status": "wrong"}, headers=h1)
    assert st_bad.status_code == 400
    st_ok = client.put(f"/api/works/{wid}/status", json={"status": "wish"}, headers=h1)
    assert st_ok.status_code == 200
    assert st_ok.json()["status_record"]["status"] == "wish"

    # 记录修改前的统计数据
    before = client.get(f"/api/works/{wid}").json()
    c0 = before["work"]["rating_count"]
    s0 = before["work"]["rating_sum"]
    star1_0 = before["distribution"]["star_1"]
    star5_0 = before["distribution"]["star_5"]

    # 非法评分 (0 / 6) 拦截
    assert client.post(
        f"/api/works/{wid}/reviews", json={"rating": 0, "content": "x"}, headers=h1
    ).status_code in (400, 422)
    assert client.post(
        f"/api/works/{wid}/reviews", json={"rating": 6, "content": "x"}, headers=h1
    ).status_code in (400, 422)

    # 发表 1 星短评
    c_resp = client.post(
        f"/api/works/{wid}/reviews",
        json={"rating": 1, "content": "测试一条1星短评"},
        headers=h1,
    )
    assert c_resp.status_code == 201
    rev_id = c_resp.json()["review"]["id"]

    # 同一用户重复打分 -> 409
    dup_rev = client.post(
        f"/api/works/{wid}/reviews",
        json={"rating": 5, "content": "重复刷分"},
        headers=h1,
    )
    assert dup_rev.status_code == 409

    # 验证统计实时增加
    after_create = client.get(f"/api/works/{wid}").json()
    assert after_create["work"]["rating_count"] == c0 + 1
    assert after_create["work"]["rating_sum"] == s0 + 1
    assert after_create["distribution"]["star_1"] == star1_0 + 1

    # 非本人不能修改/删除
    assert (
        client.put(
            f"/api/reviews/{rev_id}", json={"rating": 5, "content": "越权"}, headers=h2
        ).status_code
        == 403
    )
    assert client.delete(f"/api/reviews/{rev_id}", headers=h2).status_code == 403

    # 本人修改 1 -> 5 星
    u_resp = client.put(
        f"/api/reviews/{rev_id}",
        json={"rating": 5, "content": "二刷改五星"},
        headers=h1,
    )
    assert u_resp.status_code == 200
    after_update = client.get(f"/api/works/{wid}").json()
    assert after_update["work"]["rating_count"] == c0 + 1
    assert after_update["work"]["rating_sum"] == s0 + 5
    assert after_update["distribution"]["star_1"] == star1_0
    assert after_update["distribution"]["star_5"] == star5_0 + 1

    # 高分榜单接口正常且排名有序
    lb = client.get("/api/works/leaderboard").json()["items"]
    assert len(lb) > 0
    avgs = [float(x["avg_rating"]) for x in lb]
    assert avgs == sorted(avgs, reverse=True)

    # 本人删除短评 -> 统计精准回滚
    d_resp = client.delete(f"/api/reviews/{rev_id}", headers=h1)
    assert d_resp.status_code == 200
    after_delete = client.get(f"/api/works/{wid}").json()
    assert after_delete["work"]["rating_count"] == c0
    assert after_delete["work"]["rating_sum"] == s0
    assert after_delete["distribution"]["star_5"] == star5_0


def test_7_community_doulists_likes_follows_and_feed(client):
    u1, h1, _ = _register_and_headers(client, "社区A")
    u2, h2, _ = _register_and_headers(client, "社区B")
    works = client.get("/api/works?limit=3").json()["items"]
    w1, w2 = works[0]["id"], works[1]["id"]

    # 1. 片单创建、添加、重复添加拦截、查看、移除、删除
    dl_res = client.post(
        "/api/doulists",
        json={"title": "我的精选片单", "description": "高分佳作合集"},
        headers=h1,
    )
    assert dl_res.status_code == 201
    dl_id = dl_res.json()["doulist"]["id"]

    add_ok = client.post(
        f"/api/doulists/{dl_id}/items",
        json={"work_id": w1, "recommendation": "强烈推荐"},
        headers=h1,
    )
    assert add_ok.status_code == 201
    # 同一片单不能重复添加同一作品
    assert (
        client.post(
            f"/api/doulists/{dl_id}/items",
            json={"work_id": w1, "recommendation": "重复"},
            headers=h1,
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/doulists/{dl_id}/items",
            json={"work_id": w2, "recommendation": "第二部"},
            headers=h1,
        ).status_code
        == 201
    )

    # 其他用户可查看片单内容，但无权修改/删除
    detail = client.get(f"/api/doulists/{dl_id}")
    assert detail.status_code == 200
    assert len(detail.json()["items"]) == 2
    assert client.delete(f"/api/doulists/{dl_id}", headers=h2).status_code == 403

    # 移除作品与删除片单
    assert client.delete(f"/api/doulists/{dl_id}/items/{w1}", headers=h1).status_code == 200
    assert len(client.get(f"/api/doulists/{dl_id}").json()["items"]) == 1
    assert client.delete(f"/api/doulists/{dl_id}", headers=h1).status_code == 200
    assert client.get(f"/api/doulists/{dl_id}").status_code == 404

    # 2. 短评点赞与取消点赞
    rev_res = client.post(
        f"/api/works/{w1}/reviews",
        json={"rating": 5, "content": "社区B写的短评"},
        headers=h2,
    )
    assert rev_res.status_code == 201
    rev_id = rev_res.json()["review"]["id"]

    # 不能给自己点赞
    assert client.post(f"/api/reviews/{rev_id}/like", headers=h2).status_code == 400
    # 社区A点赞成功
    lk1 = client.post(f"/api/reviews/{rev_id}/like", headers=h1)
    assert lk1.status_code == 201
    assert lk1.json()["like_count"] == 1
    # 重复点赞被拦截
    assert client.post(f"/api/reviews/{rev_id}/like", headers=h1).status_code == 409
    # 取消点赞
    ulk = client.delete(f"/api/reviews/{rev_id}/like", headers=h1)
    assert ulk.status_code == 200
    assert ulk.json()["like_count"] == 0

    # 3. 用户关注、禁止关注自己、禁止重复关注、粉丝列表与关注动态
    assert client.post(f"/api/users/{u1['id']}/follow", headers=h1).status_code == 400
    assert client.post(f"/api/users/{u2['id']}/follow", headers=h1).status_code == 201
    assert client.post(f"/api/users/{u2['id']}/follow", headers=h1).status_code == 409

    following = client.get(f"/api/users/{u1['id']}/following").json()["items"]
    followers = client.get(f"/api/users/{u2['id']}/followers").json()["items"]
    assert any(u["id"] == u2["id"] for u in following)
    assert any(u["id"] == u1["id"] for u in followers)

    feed = client.get("/api/feed", headers=h1).json()["items"]
    assert any(item["review_id"] == rev_id for item in feed)

    # 取消关注后动态清空
    assert client.delete(f"/api/users/{u2['id']}/follow", headers=h1).status_code == 200
    feed_after = client.get("/api/feed", headers=h1).json()["items"]
    assert not any(item["review_id"] == rev_id for item in feed_after)
