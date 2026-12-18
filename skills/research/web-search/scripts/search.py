#!/usr/bin/env python3
"""
多引擎搜索 v4.0 — 国内搜索引擎聚合工具
======================================
Usage:
  python3 search.py <关键词...>                   # 自动搜索（走必应，最快最稳）
  python3 search.py <关键词...> --engine bing      # 指定必应
  python3 search.py <关键词...> --browser          # 输出浏览器搜索命令（多引擎）
  python3 search.py --list                        # 列出可用引擎和策略
"""

import requests
import re
import sys
import os
import json
import argparse
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse, quote

VERSION = "4.0.1"

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
}

ENGINES = {
    "bing": {
        "name": "必应国内版",
        "url": "https://cn.bing.com/search?q={keyword}&ensearch=0",
        "type": "通用网页",
        "method": "requests库直连 ✅",
        "note": "通用搜索首选，结果稳定",
    },
    "sogou": {
        "name": "搜狗",
        "url": "https://www.sogou.com/web?query={keyword}",
        "type": "通用网页",
        "method": "requests库直连 ✅",
        "note": "补充搜索，某些关键词有不同结果",
    },
    "so360": {
        "name": "360搜索",
        "url": "https://www.so.com/s?q={keyword}",
        "type": "通用网页",
        "method": "requests库直连 ⚠️",
        "note": "有时触发验证码，不稳定",
    },
    "wechat": {
        "name": "搜狗微信",
        "url": "https://weixin.sogou.com/weixin?type=2&s_from=input&query={keyword}",
        "type": "微信公众号",
        "method": "requests库直连 ✅",
        "note": "独家微信公众号内容搜索",
    },
    "baike": {
        "name": "百度百科",
        "url": "https://qianfan.baidubce.com/v2/ai_search/web_search",
        "type": "百科知识",
        "method": "百度千帆 AI Search API ✅",
        "note": "通过百度千帆PAI搜索百科，需 BAIDU_API_KEY 环境变量",
    },
    "kr36": {
        "name": "36氪",
        "url": "https://www.36kr.com/search/articles/{keyword}",
        "type": "科技商业",
        "method": "浏览器搜索 🌐",
        "note": "科技/创投/商业资讯",
    },
    "eastmoney": {
        "name": "东方财富",
        "url": "https://so.eastmoney.com/news/s?keyword={keyword}",
        "type": "财经",
        "method": "Requests直连 ✅",
        "note": "财经/股票/基金新闻",
    },
    "199it": {
        "name": "199IT",
        "url": "https://www.199it.com/?s={keyword}",
        "type": "行业报告",
        "method": "requests库直连 ✅",
        "note": "互联网行业数据报告",
    },
    "github": {
        "name": "GitHub",
        "url": "https://github.com/search?q={keyword}",
        "type": "代码/开源",
        "method": "requests库直连 ⚠️",
        "note": "GitHub代码搜索，有时触发限流",
    },
}


def _baidu_ai_search_api(query, count=5):
    """调用百度千帆 AI Search API（通用封装）"""
    api_key = os.getenv("BAIDU_API_KEY")
    if not api_key:
        return {"engine": "百度AI搜索", "status": "error", "error": "BAIDU_API_KEY 环境变量未设置"}

    url = "https://qianfan.baidubce.com/v2/ai_search/web_search"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "X-Appbuilder-From": "openclaw",
        "Content-Type": "application/json",
    }
    request_body = {
        "messages": [{"content": query, "role": "user"}],
        "search_source": "baidu_search_v2",
        "resource_type_filter": [{"type": "web", "top_k": count}],
    }
    try:
        r = requests.post(url, json=request_body, headers=headers, timeout=15)
        r.raise_for_status()
        data = r.json()
        if "code" in data:
            return {"engine": "百度AI搜索", "status": "error", "error": data.get("message", str(data))}
        return {"engine": "百度AI搜索", "status": "ok", "total": len(data.get("references", [])), "results": data.get("references", [])}
    except Exception as e:
        return {"engine": "百度AI搜索", "status": "error", "error": str(e)}


def search_baike(keyword, count=5):
    """搜索百度百科（通过百度千帆 AI Search API）"""
    # 用千帆 AI Search 搜 "关键词 百度百科"
    api_result = _baidu_ai_search_api(f"{keyword} 百度百科", count=count)
    if api_result["status"] == "error":
        return api_result

    # 过滤出 baike.baidu.com 的结果
    baike_results = []
    for item in api_result.get("results", []):
        url = item.get("url", "")
        if "baike.baidu.com" in url:
            baike_results.append({
                "title": item.get("title", keyword),
                "url": url,
                "snippet": item.get("content", item.get("markdown_text", ""))[:300],
            })

    if not baike_results:
        # 没有 baike.baidu.com 结果，返回通用结果供参考
        for item in api_result.get("results", [])[:count]:
            baike_results.append({
                "title": item.get("title", keyword),
                "url": item.get("url", ""),
                "snippet": item.get("content", item.get("markdown_text", ""))[:300],
            })

    return {
        "engine": "百度百科",
        "status": "ok",
        "total": len(baike_results),
        "results": baike_results,
    }


def search_bing(keyword, count=5):
    import urllib.parse
    encoded = urllib.parse.quote(keyword)
    url = f"https://cn.bing.com/search?q={encoded}&ensearch=0&count={count}"
    try:
        r = requests.get(url, headers=HEADERS, timeout=10)
        if r.status_code != 200:
            return {"engine": "必应国内版", "status": "error", "error": f"HTTP {r.status_code}"}
        html = r.text
        items = re.findall(r'<h2><a[^>]*href="(https?://[^"]+)"[^>]*>(.*?)</a>', html, re.DOTALL)
        results = []
        for href, title_html in items:
            title = re.sub(r'<[^>]+>', '', title_html).strip()
            if title:
                results.append({"title": title, "url": href, "snippet": ""})
        return {"engine": "必应国内版", "status": "ok", "total": len(results), "results": results}
    except Exception as e:
        return {"engine": "必应国内版", "status": "error", "error": str(e)}


def search_sogou(keyword, count=5):
    import urllib.parse
    encoded = urllib.parse.quote(keyword)
    url = f"https://www.sogou.com/web?query={encoded}"
    try:
        r = requests.get(url, headers=HEADERS, timeout=10)
        if r.status_code != 200:
            return {"engine": "搜狗", "status": "error", "error": f"HTTP {r.status_code}"}
        html = r.text
        items = re.findall(r'<h3[^>]*>.*?<a[^>]*href="(/link\?[^"]+)"[^>]*>(.*?)</a>', html, re.DOTALL)
        results = []
        for href, title_html in items:
            title = re.sub(r'<[^>]+>', '', title_html).strip()
            if title:
                full_url = f"https://www.sogou.com{href}" if href.startswith("/") else href
                results.append({"title": title, "url": full_url, "snippet": ""})
        return {"engine": "搜狗", "status": "ok", "total": len(results), "results": results}
    except Exception as e:
        return {"engine": "搜狗", "status": "error", "error": str(e)}


def search_so360(keyword, count=5):
    import urllib.parse
    encoded = urllib.parse.quote(keyword)
    url = f"https://www.so.com/s?q={encoded}"
    try:
        r = requests.get(url, headers=HEADERS, timeout=10)
        if r.status_code != 200:
            return {"engine": "360搜索", "status": "error", "error": f"HTTP {r.status_code}"}
        html = r.text
        items = re.findall(r'<h3[^>]*>.*?<a[^>]*href="(https?://[^"]+)"[^>]*>(.*?)</a>', html, re.DOTALL)
        results = []
        for href, title_html in items:
            title = re.sub(r'<[^>]+>', '', title_html).strip()
            if title:
                results.append({"title": title, "url": href, "snippet": ""})
        return {"engine": "360搜索", "status": "ok", "total": len(results), "results": results}
    except Exception as e:
        return {"engine": "360搜索", "status": "error", "error": str(e)}


def search_wechat(keyword, count=5):
    import urllib.parse
    encoded = urllib.parse.quote(keyword)
    url = f"https://weixin.sogou.com/weixin?type=2&s_from=input&query={encoded}"
    try:
        r = requests.get(url, headers=HEADERS, timeout=10)
        if r.status_code != 200:
            return {"engine": "搜狗微信", "status": "error", "error": f"HTTP {r.status_code}"}
        html = r.text
        items = re.findall(r'<h3[^>]*>.*?<a[^>]*href="(//mp\.weixin\.qq\.com[^"]+)"[^>]*>(.*?)</a>', html, re.DOTALL)
        results = []
        for href, title_html in items:
            title = re.sub(r'<[^>]+>', '', title_html).strip()
            if title:
                results.append({"title": title, "url": f"https:{href}", "snippet": ""})
        return {"engine": "搜狗微信", "status": "ok", "total": len(results), "results": results}
    except Exception as e:
        return {"engine": "搜狗微信", "status": "error", "error": str(e)}


def search_199it(keyword, count=5):
    import urllib.parse
    encoded = urllib.parse.quote(keyword)
    url = f"https://www.199it.com/?s={encoded}"
    try:
        r = requests.get(url, headers=HEADERS, timeout=10)
        if r.status_code != 200:
            return {"engine": "199IT", "status": "error", "error": f"HTTP {r.status_code}"}
        html = r.text
        items = re.findall(r'<h2[^>]*>.*?<a[^>]*href="(https?://[^"]+)"[^>]*>(.*?)</a>', html, re.DOTALL)
        results = []
        for href, title_html in items:
            title = re.sub(r'<[^>]+>', '', title_html).strip()
            if title:
                results.append({"title": title, "url": href, "snippet": ""})
        return {"engine": "199IT", "status": "ok", "total": len(results), "results": results}
    except Exception as e:
        return {"engine": "199IT", "status": "error", "error": str(e)}


def search_github(keyword, count=5):
    import urllib.parse
    encoded = urllib.parse.quote(keyword)
    url = f"https://github.com/search?q={encoded}"
    try:
        r = requests.get(url, headers=HEADERS, timeout=10)
        if r.status_code != 200:
            return {"engine": "GitHub", "status": "error", "error": f"HTTP {r.status_code}"}
        html = r.text
        repo_links = re.findall(r'<a[^>]*href="(/([^/"]+)/([^/"]+))"[^>]*class="[^"]*prc[^"]*"', html)
        results = []
        for href, owner, repo in repo_links[:count]:
            results.append({"title": f"{owner}/{repo}", "url": f"https://github.com{href}", "snippet": ""})
        if not results:
            items = re.findall(r'<a[^>]*href="/([^/"]+/[^/"]+)"[^>]*>([^<]+)</a>', html)
            seen = set()
            for href, title in items:
                if href not in seen and len(href.split("/")) == 2:
                    seen.add(href)
                    results.append({"title": title.strip(), "url": f"https://github.com/{href}", "snippet": ""})
        return {"engine": "GitHub", "status": "ok", "total": len(results), "results": results}
    except Exception as e:
        return {"engine": "GitHub", "status": "error", "error": str(e)}


def search_kr36(keyword, count=5):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return {"engine": "36氪", "status": "error", "error": "playwright 未安装"}
    import urllib.parse
    encoded = urllib.parse.quote(keyword)
    url = f"https://www.36kr.com/search/articles/{encoded}"
    try:
        from playwright.sync_api import sync_playwright as sp
        with sp() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            page.goto(url, wait_until="domcontentloaded")
            page.wait_for_timeout(3000)
            items = page.eval_on_selector_all(
                "h3 > a, .article-item-title",
                "els => els.map(el => ({title: el.textContent.trim(), href: el.href}))"
            )
            browser.close()
        results = []
        for item in items[:count]:
            title = item.get("title", "")
            href = item.get("href", "")
            if title:
                results.append({"title": title, "url": href, "snippet": ""})
        return {"engine": "36氪", "status": "ok", "total": len(results), "results": results}
    except Exception as e:
        return {"engine": "36氪", "status": "error", "error": str(e)}


def search_sina(keyword, count=5):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return {"engine": "新浪新闻", "status": "error", "error": "playwright 未安装"}
    import urllib.parse
    encoded = urllib.parse.quote(keyword)
    url = f"https://search.sina.com.cn/?q={encoded}&c=news&range=all&sort=time"
    try:
        from playwright.sync_api import sync_playwright as sp
        with sp() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            page.goto(url, wait_until="domcontentloaded")
            page.wait_for_timeout(3000)
            items = page.eval_on_selector_all(
                "h2 > a, .r-title",
                "els => els.map(el => ({title: el.textContent.trim(), href: el.href}))"
            )
            browser.close()
        results = []
        for item in items[:count]:
            title = item.get("title", "")
            href = item.get("href", "")
            if title:
                results.append({"title": title, "url": href, "snippet": ""})
        return {"engine": "新浪新闻", "status": "ok", "total": len(results), "results": results}
    except Exception as e:
        return {"engine": "新浪新闻", "status": "error", "error": str(e)}


def format_results(data):
    """格式化输出"""
    status = data.get("status", "error")
    engine = data.get("engine", "?")

    if status == "error":
        return f"  ⚠ {engine}: {data.get('error', '失败')}"

    results = data.get("results", [])
    if not results:
        return f"  📭 {engine}: 无结果"

    lines = [f"  🔍 {engine}（{data.get('total', len(results))}条）"]
    for i, r in enumerate(results[:10], 1):
        title = r.get("title", "?")[:60]
        url = r.get("url", "?")
        snippet = r.get("snippet", "")
        lines.append(f"    {i}. {title}")
        lines.append(f"       {url}")
        if snippet:
            lines.append(f"       {snippet[:100]}")
    return "\n".join(lines)


def search_all(keyword, count=5):
    """全线引擎并行搜索"""
    results = {}
    engines = {
        "baike": search_baike,
        "bing": search_bing,
        "sogou": search_sogou,
        "so360": search_so360,
        "wechat": search_wechat,
        "199it": search_199it,
        "github": search_github,
    }
    with ThreadPoolExecutor(max_workers=7) as executor:
        future_map = {executor.submit(fn, keyword, count): name for name, fn in engines.items()}
        for future in as_completed(future_map):
            name = future_map[future]
            try:
                results[name] = future.result()
            except Exception as e:
                results[name] = {"engine": ENGINES.get(name, {}).get("name", name), "status": "error", "error": str(e)}
    return results


def main():
    parser = argparse.ArgumentParser(description=f"多引擎搜索 v{VERSION}")
    parser.add_argument("keywords", nargs="*", help="搜索关键词")
    parser.add_argument("--engine", "-e", default="auto",
                        choices=["auto", "bing", "sogou", "so360", "wechat", "199it", "github", "baike"],
                        help="引擎 (默认: auto=所有引擎全线启动)")
    parser.add_argument("--count", "-n", type=int, default=5, help="每个引擎结果数")
    parser.add_argument("--browser", action="store_true", help="仅输出浏览器搜索命令")
    parser.add_argument("--list", action="store_true", help="列出可用引擎")
    parser.add_argument("--all", action="store_true", help="所有引擎并行搜索")
    args = parser.parse_args()

    if args.list:
        print(f"可用引擎（{len(ENGINES)}个）:")
        print("=" * 40)
        for key, info in ENGINES.items():
            print(f"  {key:8s} | {info['name']:10s} | {info['type']:10s} | {info['method']}")
            if info.get("note"):
                print(f"           └─ {info['note']}")
        return

    keyword = " ".join(args.keywords) if args.keywords else ""
    if not keyword:
        print("请输入搜索关键词")
        sys.exit(1)

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    if args.browser:
        # 输出浏览器搜索命令
        print(f"# 关键词: {keyword}")
        print(f"# 时间: {now}")
        print(f"# 浏览器搜索命令：")
        for key, info in ENGINES.items():
            url = info["url"].replace("{keyword}", quote(keyword))
            print(f"  # {info['name']}: {url}")
        return

    if args.engine == "auto" or args.all:
        # 全线搜索
        print(f"{'=' * 60}")
        print(f"  『{keyword}』全线搜索结果 — {now}")
        print(f"{'=' * 60}")
        results = search_all(keyword, args.count)
        for engine_name, data in results.items():
            print()
            print(format_results(data))
        return

    # 单引擎搜索
    engine_map = {
        "bing": search_bing,
        "sogou": search_sogou,
        "so360": search_so360,
        "wechat": search_wechat,
        "baike": search_baike,
        "199it": search_199it,
        "github": search_github,
    }

    fn = engine_map.get(args.engine)
    if not fn:
        print(f"未知引擎: {args.engine}")
        sys.exit(1)

    print(f"{'=' * 60}")
    print(f"  『{keyword}』搜索结果 — {now}")
    print(f"{'=' * 60}")
    data = fn(keyword, args.count)
    print()
    print(format_results(data))


if __name__ == "__main__":
    main()
