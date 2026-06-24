import time
import re
import os
import json
from datetime import datetime

import requests
from bs4 import BeautifulSoup
import undetected_chromedriver as uc
from selenium.webdriver.common.by import By

from django.shortcuts import render
from django.views.decorators.csrf import csrf_exempt
from django.http import JsonResponse
from dotenv import load_dotenv
from openai import OpenAI

# ── 環境設定（沿用既有 Gemini 設定） ─────────────────────────────────────
load_dotenv()

api_key = os.getenv("NEWS_KEY")
if not api_key:
    raise ValueError("NEWS_KEY not found in .env")

client = OpenAI(
    base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
    api_key=api_key,
)
MODEL_NAME = "gemini-2.0-flash-lite"   # 可依需求替換

# ── Yahoo 新聞分類 → URL slug 對照表 ─────────────────────────────────────
CATEGORY_SLUG = {
    "政治": "politics",
    "科技": "tech",
    "運動": "sports",
    "娛樂": "entertainment",
    "產經": "business",
    "國際": "world",
    "社會": "society",
    "生活": "lifestyle",
    "健康": "health",
}

MAX_ARTICLES = 5   # 目標爬取篇數


# ── 首頁 view ─────────────────────────────────────────────────────────────
def home(request):
    categories = list(CATEGORY_SLUG.keys())
    return render(request, "app_yahoo_news_report/home.html", {"categories": categories})


# ── 爬蟲：從 Yahoo 分類首頁取得新聞 URL 清單 ─────────────────────────────
def _get_news_urls(driver, category_url, target_date: datetime.date, max_articles: int) -> list:
    """
    用 Selenium 滾動 Yahoo 分類頁，收集符合目標日期的新聞 URL。
    先從列表頁快速篩，不足再進入文章確認發布日期。
    """
    driver.get(category_url)
    time.sleep(5)

    # 滾動以載入更多新聞
    for _ in range(5):
        driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
        time.sleep(0.5)

    links = driver.find_elements(By.TAG_NAME, "a")
    candidate_urls = []
    seen = set()

    for link in links:
        try:
            href = link.get_attribute("href") or ""
            if (
                ".html" in href
                and "tw.news.yahoo.com" in href
                and href not in seen
            ):
                seen.add(href)
                candidate_urls.append(href)
        except Exception:
            continue

    return candidate_urls


# ── 爬蟲：用 requests 取得單篇新聞內容與日期 ─────────────────────────────
def _get_article_content(url: str) -> dict | None:
    """
    回傳 {"title", "content", "published_date", "url"} 或 None。
    """
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 Chrome/124.0.0.0 Safari/537.36"
        )
    }
    try:
        time.sleep(0.8)
        res = requests.get(url, headers=headers, timeout=10)
        res.raise_for_status()
        soup = BeautifulSoup(res.text, "html.parser")

        # 標題
        title_tag = soup.find("h1")
        title = title_tag.get_text(strip=True) if title_tag else "無標題"

        # 發布日期
        time_tag = soup.find("time")
        pub_date = None
        if time_tag and time_tag.has_attr("datetime"):
            try:
                pub_date = datetime.strptime(time_tag["datetime"][:10], "%Y-%m-%d").date()
            except ValueError:
                pass
        if pub_date is None:
            return None  # 無法判斷日期，跳過

        # 內文（沿用既有過濾邏輯）
        STOP_KEYWORDS = (
            "看更多相關新聞", "更多Newtalk", "延伸閱讀", "查看原文",
            "更多新聞報導", "更多 NOWnews", "看更多新聞",
        )
        SKIP_KEYWORDS = ("加入為 Google 偏好來源", "將 Yahoo 設為首選來源")

        article_body = soup.find("div", class_="caas-body") or soup.find("article")
        paragraphs = []

        if article_body:
            for p in article_body.find_all("p"):
                text = p.get_text(strip=True)
                if not text or len(text) < 5:
                    continue
                if any(kw in text for kw in SKIP_KEYWORDS):
                    continue
                if any(kw in text for kw in STOP_KEYWORDS):
                    break
                paragraphs.append(text)
        else:
            for p in soup.find_all("p"):
                text = p.get_text(strip=True)
                if len(text) > 10 and not any(kw in text for kw in SKIP_KEYWORDS):
                    paragraphs.append(text)

        content = "\n".join(paragraphs)
        if not content:
            return None

        return {
            "title": title,
            "content": content[:300],   # 截斷避免 prompt 過長
            "published_date": pub_date,
            "url": url,
        }

    except Exception:
        return None


# ── 主爬蟲流程（無頭 Chrome） ────────────────────────────────────────────
def _scrape_yahoo_news(category: str, target_date: datetime.date) -> list[dict]:
    """
    啟動 UC Chrome → 爬取目標分類 + 日期的新聞，回傳最多 MAX_ARTICLES 篇。
    """
    slug = CATEGORY_SLUG.get(category, "politics")
    category_url = f"https://tw.news.yahoo.com/{slug}/"

    options_uc = uc.ChromeOptions()
    options_uc.add_argument("--headless=new")
    options_uc.add_argument("--no-sandbox")
    options_uc.add_argument("--disable-dev-shm-usage")

    driver = uc.Chrome(options=options_uc, version_main=148)
    driver.set_window_size(1920, 1080)

    articles = []
    try:
        candidate_urls = _get_news_urls(driver, category_url, target_date, MAX_ARTICLES)

        for url in candidate_urls:
            if len(articles) >= MAX_ARTICLES:
                break
            data = _get_article_content(url)
            if data and data["published_date"] == target_date:
                articles.append(data)

    finally:
        driver.quit()

    return articles


# ── Gemini：產生摘要與趨勢報告 ───────────────────────────────────────────
def _generate_report(articles: list[dict], category: str, target_date: datetime.date) -> str:
    """
    將 10 篇新聞整理成 prompt 後呼叫 Gemini，回傳 Markdown 報告。
    """
    date_str = target_date.strftime("%Y年%m月%d日")

    # 整理新聞清單文字
    news_block = ""
    for i, art in enumerate(articles, 1):
        news_block += (
            f"\n#### 第 {i} 篇：{art['title']}\n"
            f"來源：{art['url']}\n"
            f"{art['content'][:800]}\n"
        )

    system_prompt = (
        f"你是一位資深新聞分析師，專精於台灣{category}新聞的趨勢研判。"
        "請使用繁體中文，以 Markdown 格式撰寫專業報告。"
    )

    user_prompt = f"""以下是 {date_str} 台灣 Yahoo 新聞【{category}】版的最新 {len(articles)} 篇報導：

{news_block}

---

請根據上述新聞，撰寫一份至少 600 字的分析報告，內容需包含：

1. **今日重點摘要**：簡要說明今日最重要的 3～5 則新聞
2. **議題趨勢分析**：歸納今日新聞的主要話題群組，說明各議題的輿論走向
3. **關鍵人物／事件**：列出今日出現頻率最高的人物或事件，並說明其重要性
4. **整體輿論氛圍**：判斷今日{category}新聞的整體情緒傾向（樂觀／中立／緊張）
5. **後續觀察建議**：針對重要議題，提供未來 3～7 天的觀察重點

請確保報告具有連貫性與分析深度，避免逐條列點而缺乏整合。
"""

    response = client.chat.completions.create(
        model=MODEL_NAME,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user",   "content": user_prompt},
        ],
        timeout=120,
    )
    return response.choices[0].message.content


# ── API endpoint ─────────────────────────────────────────────────────────
@csrf_exempt
def api_get_yahoo_news_report(request):
    """
    POST 參數：
        date     : YYYY-MM-DD
        category : 政治 / 科技 / 運動 … (見 CATEGORY_SLUG)
    回傳 JSON：
        {
            "report"  : "<markdown string>",
            "articles": [{"title", "url", "published_date"}, ...]
        }
    或 {"error": "..."}
    """
    if request.method != "POST":
        return JsonResponse({"error": "只接受 POST 請求"}, status=405)

    date_str  = request.POST.get("date", "").strip()
    category  = request.POST.get("category", "政治").strip()

    # ── 驗證日期 ──
    try:
        target_date = datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        return JsonResponse({"error": f"日期格式錯誤，請使用 YYYY-MM-DD，收到：{date_str}"})

    if category not in CATEGORY_SLUG:
        return JsonResponse({"error": f"不支援的分類：{category}"})

    # ── 爬蟲 ──
    try:
        articles = _scrape_yahoo_news(category, target_date)
    except Exception as e:
        return JsonResponse({"error": f"爬蟲執行失敗：{str(e)}"})

    if not articles:
        return JsonResponse({
            "error": f"在 {date_str} 的【{category}】分類中找不到符合條件的新聞，"
                     "請確認日期是否正確或改選其他分類。"
        })

    # ── AI 報告 ──
    try:
        report = _generate_report(articles, category, target_date)
    except Exception as e:
        return JsonResponse({"error": f"AI 報告生成失敗：{str(e)}"})

    # 回傳報告 + 新聞清單（供前端渲染文章列表）
    return JsonResponse({
        "report": report,
        "articles": [
            {
                "title": a["title"],
                "url":   a["url"],
                "published_date": str(a["published_date"]),
            }
            for a in articles
        ],
    })