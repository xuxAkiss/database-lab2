#!/usr/bin/env python3
"""
豆瓣公开数据礼貌爬虫（电影 Top250 + 图书 Top250）。
- 使用本地 HTML 缓存（data/raw_cache/），避免重复请求
- 内置随机延迟（1.5~2.8 秒）和浏览器请求头
- 严格遵守反爬规则：若触发登录跳转、验证码或 403/418 限流，立即停止并报错，不尝试绕过
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import sys
import time
from pathlib import Path
from typing import Any

import requests
from bs4 import BeautifulSoup, Tag
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
CACHE_DIR = DATA_DIR / "raw_cache"
RAW_OUTPUT_PATH = DATA_DIR / "raw_works.json"

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Connection": "keep-alive",
}


class DoubanBlockedError(RuntimeError):
    """遇到登录墙、验证码或反爬限流时抛出，立即中止抓取。"""


def clean_text(text: str | None) -> str:
    if not text:
        return ""
    return re.sub(r"\s+", " ", text).strip()


def extract_douban_id(url: str) -> str:
    m = re.search(r"/subject/(\d+)/?", url)
    return m.group(1) if m else ""


def extract_star_rating(container: Tag) -> int | None:
    for span in container.find_all("span"):
        classes = span.get("class") or []
        for cls in classes:
            m = re.match(r"allstar(\d)0$", cls)
            if m:
                val = int(m.group(1))
                if 1 <= val <= 5:
                    return val
    return None


def check_anti_bot(resp: requests.Response, requested_url: str) -> None:
    final_url = resp.url or ""
    if resp.status_code in (403, 418, 429):
        raise DoubanBlockedError(
            f"HTTP {resp.status_code} intercepted at {requested_url} -> {final_url}"
        )
    if any(k in final_url.lower() for k in ("sec.douban.com", "accounts.douban.com", "captcha")):
        raise DoubanBlockedError(
            f"Redirected to verification/login page: {requested_url} -> {final_url}"
        )
    snippet = resp.text[:3000]
    if "检测到有异常请求" in snippet or "请先登录" in snippet and "subject" not in final_url:
        raise DoubanBlockedError(
            f"Anti-bot/login prompt detected in HTML for {requested_url}"
        )


def fetch_html(
    session: requests.Session,
    url: str,
    cache_name: str,
    delay_range: tuple[float, float] = (1.5, 2.8),
) -> str:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_file = CACHE_DIR / cache_name
    if cache_file.exists():
        text = cache_file.read_text(encoding="utf-8")
        if len(text) > 500 and "检测到有异常请求" not in text:
            return text

    time.sleep(random.uniform(*delay_range))
    resp = session.get(url, timeout=20, allow_redirects=True)
    check_anti_bot(resp, url)
    resp.raise_for_status()
    resp.encoding = resp.apparent_encoding or "utf-8"
    html = resp.text
    cache_file.write_text(html, encoding="utf-8")
    return html


def parse_info_kv(info_el: Tag | None) -> dict[str, str]:
    """解析豆瓣 #info 区域的键值对文本（按 <br> 分段，兼容电影与图书页面）。"""
    if not info_el:
        return {}
    raw_html = str(info_el)
    result: dict[str, str] = {}
    for chunk in re.split(r"<br\s*/?>", raw_html, flags=re.IGNORECASE):
        chunk_text = clean_text(BeautifulSoup(chunk, "lxml").get_text(" "))
        if not chunk_text:
            continue
        chunk_text = re.sub(r"\s*[:：]\s*", ":", chunk_text, count=1)
        if ":" not in chunk_text:
            continue
        key, val = chunk_text.split(":", 1)
        key = clean_text(key)
        val = clean_text(val)
        if key and val:
            result[key] = val
    return result


def parse_short_comments(soup: BeautifulSoup, limit: int = 6) -> list[dict[str, Any]]:
    comments: list[dict[str, Any]] = []
    selectors = [
        "#hot-comments .comment-item",
        "#comment-list-wrapper .comment-item",
        ".comment-list .comment-item",
    ]
    items: list[Tag] = []
    for sel in selectors:
        found = soup.select(sel)
        if found:
            items = found
            break

    for item in items:
        rating = extract_star_rating(item)
        if rating is None:
            continue
        author_el = item.select_one(".comment-info a")
        author_name = clean_text(author_el.get_text()) if author_el else "豆瓣网友"
        if not author_name:
            author_name = "豆瓣网友"

        date_el = item.select_one(".comment-time")
        comment_date = clean_text(date_el.get("title") or date_el.get_text()) if date_el else ""

        content_el = (
            item.select_one("p.comment-content span.short")
            or item.select_one("span.short")
            or item.select_one("p.comment-content")
        )
        content = clean_text(content_el.get_text()) if content_el else ""
        if not content:
            continue

        comments.append(
            {
                "author_name": author_name,
                "rating": rating,
                "content": content,
                "comment_date": comment_date,
            }
        )
        if len(comments) >= limit:
            break
    return comments


def crawl_movie_list(session: requests.Session, limit: int) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    start = 0
    while len(entries) < limit:
        url = f"https://movie.douban.com/top250?start={start}"
        html = fetch_html(session, url, f"movie_top250_{start}.html")
        soup = BeautifulSoup(html, "lxml")
        cards = soup.select("ol.grid_view li .item")
        if not cards:
            break
        for card in cards:
            link_el = card.select_one(".hd a")
            if not link_el:
                continue
            href = link_el.get("href", "")
            douban_id = extract_douban_id(href)
            if not douban_id:
                continue
            title_spans = link_el.select("span.title")
            title = clean_text(title_spans[0].get_text()) if title_spans else ""
            orig_title = (
                clean_text(title_spans[1].get_text()).lstrip("/ ")
                if len(title_spans) > 1
                else ""
            )
            img_el = card.select_one(".pic img")
            cover_url = img_el.get("src", "") if img_el else ""
            rating_el = card.select_one(".rating_num")
            douban_rating = clean_text(rating_el.get_text()) if rating_el else ""

            entries.append(
                {
                    "douban_id": douban_id,
                    "detail_url": href,
                    "title": title,
                    "original_title": orig_title,
                    "cover_url": cover_url,
                    "douban_rating": douban_rating,
                }
            )
            if len(entries) >= limit:
                break
        start += 25
    return entries


def parse_movie_detail(
    session: requests.Session, item: dict[str, Any]
) -> dict[str, Any]:
    douban_id = item["douban_id"]
    html = fetch_html(session, item["detail_url"], f"movie_{douban_id}.html")
    soup = BeautifulSoup(html, "lxml")

    h1_title = soup.select_one('h1 span[property="v:itemreviewed"]')
    full_title = clean_text(h1_title.get_text()) if h1_title else item["title"]
    title = item["title"] or full_title
    original_title = item["original_title"]
    if not original_title and full_title.startswith(title) and len(full_title) > len(title):
        original_title = clean_text(full_title[len(title):])

    year_el = soup.select_one("h1 span.year")
    year_match = re.search(r"(\d{4})", year_el.get_text() if year_el else "")
    release_year = int(year_match.group(1)) if year_match else None

    info_el = soup.select_one("#info")
    info_kv = parse_info_kv(info_el)

    director_links = [clean_text(a.get_text()) for a in soup.select('#info a[rel="v:directedBy"]')]
    creator = " / ".join([d for d in director_links if d]) or info_kv.get("导演", "未知导演")

    genres = [clean_text(g.get_text()) for g in soup.select('#info span[property="v:genre"]')]
    country = info_kv.get("制片国家/地区", "")
    runtime_el = soup.select_one('#info span[property="v:runtime"]')
    runtime = clean_text(runtime_el.get_text()) if runtime_el else info_kv.get("片长", "")
    release_date_el = soup.select_one('#info span[property="v:initialReleaseDate"]')
    release_date = (
        clean_text(release_date_el.get_text())
        if release_date_el
        else info_kv.get("上映日期", "")
    )
    actors = [clean_text(a.get_text()) for a in soup.select('#info a[rel="v:starring"]')][:5]

    summary_el = soup.select_one('#link-report-intra span.all.hidden') or soup.select_one(
        'span[property="v:summary"]'
    )
    summary = clean_text(summary_el.get_text()) if summary_el else ""

    avg_el = soup.select_one('strong[property="v:average"]')
    rating_str = clean_text(avg_el.get_text()) if avg_el else item["douban_rating"]
    douban_rating = float(rating_str) if re.match(r"^\d+(\.\d+)?$", rating_str) else None

    comments = parse_short_comments(soup, limit=6)
    if len(comments) < 3:
        try:
            c_url = f"https://movie.douban.com/subject/{douban_id}/comments?status=P"
            c_html = fetch_html(session, c_url, f"movie_{douban_id}_comments.html")
            c_soup = BeautifulSoup(c_html, "lxml")
            more_comments = parse_short_comments(c_soup, limit=6)
            if len(more_comments) > len(comments):
                comments = more_comments
        except DoubanBlockedError:
            raise
        except Exception:
            pass

    return {
        "douban_id": douban_id,
        "work_type": "movie",
        "title": title,
        "original_title": original_title,
        "release_year": release_year,
        "release_date": release_date[:32],
        "creator": creator,
        "tags": genres,
        "summary": summary,
        "cover_url": item["cover_url"],
        "douban_rating": douban_rating,
        "metadata": {
            "country": country,
            "runtime": runtime,
            "actors": actors,
            "language": info_kv.get("语言", ""),
        },
        "reviews": comments,
    }


def crawl_book_list(session: requests.Session, limit: int) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    start = 0
    while len(entries) < limit:
        url = f"https://book.douban.com/top250?start={start}"
        html = fetch_html(session, url, f"book_top250_{start}.html")
        soup = BeautifulSoup(html, "lxml")
        rows = soup.select("table tr.item")
        if not rows:
            break
        for row in rows:
            link_el = row.select_one(".pl2 a")
            if not link_el:
                continue
            href = link_el.get("href", "")
            douban_id = extract_douban_id(href)
            if not douban_id:
                continue
            title = clean_text(link_el.get("title") or link_el.get_text())
            sub_el = row.select_one(".pl2 span")
            orig_title = clean_text(sub_el.get_text()) if sub_el else ""
            img_el = row.select_one("a.nbg img")
            cover_url = img_el.get("src", "") if img_el else ""
            rating_el = row.select_one(".rating_nums")
            douban_rating = clean_text(rating_el.get_text()) if rating_el else ""

            entries.append(
                {
                    "douban_id": douban_id,
                    "detail_url": href,
                    "title": title,
                    "original_title": orig_title,
                    "cover_url": cover_url,
                    "douban_rating": douban_rating,
                }
            )
            if len(entries) >= limit:
                break
        start += 25
    return entries


def parse_book_detail(
    session: requests.Session, item: dict[str, Any]
) -> dict[str, Any]:
    douban_id = item["douban_id"]
    html = fetch_html(session, item["detail_url"], f"book_{douban_id}.html")
    soup = BeautifulSoup(html, "lxml")

    h1_title = soup.select_one('h1 span[property="v:itemreviewed"]')
    title = clean_text(h1_title.get_text()) if h1_title else item["title"]

    info_el = soup.select_one("#info")
    info_kv = parse_info_kv(info_el)

    creator = info_kv.get("作者", "佚名")
    original_title = info_kv.get("原作名", item["original_title"])
    pub_date = info_kv.get("出版年") or info_kv.get("出版时间") or ""
    year_match = re.search(r"(\d{4})", pub_date)
    release_year = int(year_match.group(1)) if year_match else None

    tag_els = soup.select("#db-tags-section a.tag")
    tags = [clean_text(t.get_text()) for t in tag_els[:5] if clean_text(t.get_text())]
    if not tags:
        crit_match = re.search(r"criteria\s*=\s*'([^']+)'", html)
        if crit_match:
            norm_title = re.sub(r"[·\s（）()]", "", title)
            norm_creator = re.sub(r"[·\s（）()]", "", creator)
            for token in crit_match.group(1).split("|"):
                if not token.startswith("7:"):
                    continue
                t_val = clean_text(token[2:])
                norm_t = re.sub(r"[·\s（）()]", "", t_val)
                if not t_val or norm_t == norm_title or (norm_t and norm_t in norm_creator):
                    continue
                if t_val not in tags:
                    tags.append(t_val)
                if len(tags) >= 5:
                    break

    summary_el = (
        soup.select_one("#link-report .all.hidden .intro")
        or soup.select_one("#link-report .intro")
    )
    summary = clean_text(summary_el.get_text()) if summary_el else ""

    avg_el = soup.select_one('strong[property="v:average"]')
    rating_str = clean_text(avg_el.get_text()) if avg_el else item["douban_rating"]
    douban_rating = float(rating_str) if re.match(r"^\d+(\.\d+)?$", rating_str) else None

    comments = parse_short_comments(soup, limit=6)
    if len(comments) < 3:
        try:
            c_url = f"https://book.douban.com/subject/{douban_id}/comments/"
            c_html = fetch_html(session, c_url, f"book_{douban_id}_comments.html")
            c_soup = BeautifulSoup(c_html, "lxml")
            more_comments = parse_short_comments(c_soup, limit=6)
            if len(more_comments) > len(comments):
                comments = more_comments
        except DoubanBlockedError:
            raise
        except Exception:
            pass

    return {
        "douban_id": douban_id,
        "work_type": "book",
        "title": title,
        "original_title": original_title,
        "release_year": release_year,
        "release_date": pub_date[:32],
        "creator": creator,
        "tags": tags,
        "summary": summary,
        "cover_url": item["cover_url"],
        "douban_rating": douban_rating,
        "metadata": {
            "publisher": info_kv.get("出版社", ""),
            "pages": info_kv.get("页数", ""),
            "isbn": info_kv.get("ISBN", ""),
            "translator": info_kv.get("译者", ""),
        },
        "reviews": comments,
    }


def main() -> int:
    load_dotenv(ROOT_DIR / ".env")
    parser = argparse.ArgumentParser(description="抓取豆瓣电影与图书公开示例数据")
    parser.add_argument("--movies", type=int, default=20, help="抓取电影数量（默认 20）")
    parser.add_argument("--books", type=int, default=10, help="抓取图书数量（默认 10）")
    parser.add_argument(
        "--cookie",
        type=str,
        default=os.environ.get("DOUBAN_COOKIE", ""),
        help="可选豆瓣 Cookie",
    )
    args = parser.parse_args()

    session = requests.Session()
    session.headers.update(DEFAULT_HEADERS)
    if args.cookie:
        session.headers["Cookie"] = args.cookie

    results: list[dict[str, Any]] = []
    try:
        if args.movies > 0:
            print(f"[1/2] 正在获取电影 Top250 列表（目标 {args.movies} 部）...")
            movie_list = crawl_movie_list(session, args.movies)
            for idx, m_item in enumerate(movie_list, 1):
                detail = parse_movie_detail(session, m_item)
                results.append(detail)
                print(
                    f"  电影 [{idx}/{len(movie_list)}] {detail['title']} "
                    f"(tags={len(detail['tags'])}, reviews={len(detail['reviews'])})"
                )

        if args.books > 0:
            print(f"[2/2] 正在获取图书 Top250 列表（目标 {args.books} 本）...")
            book_list = crawl_book_list(session, args.books)
            for idx, b_item in enumerate(book_list, 1):
                detail = parse_book_detail(session, b_item)
                results.append(detail)
                print(
                    f"  图书 [{idx}/{len(book_list)}] {detail['title']} "
                    f"(tags={len(detail['tags'])}, reviews={len(detail['reviews'])})"
                )
    except DoubanBlockedError as exc:
        print(f"\n[BLOCKED] 触发豆瓣防爬或验证机制，已按规范立即停止：{exc}", file=sys.stderr)
        if results:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            RAW_OUTPUT_PATH.write_text(
                json.dumps(results, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            print(f"[PARTIAL] 已保存部分结果 {len(results)} 条至 {RAW_OUTPUT_PATH}", file=sys.stderr)
        return 2

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    RAW_OUTPUT_PATH.write_text(
        json.dumps(results, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"\n[DONE] 抓取完成，共 {len(results)} 部作品，已写入 {RAW_OUTPUT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
