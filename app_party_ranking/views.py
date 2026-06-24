from django.shortcuts import render
from django.views.decorators.csrf import csrf_exempt
from django.http import JsonResponse

# 沿用既有模組取得資料
from app_user_keyword.views import filter_dataFrame

import json
from collections import defaultdict

# ── 固定政黨清單與對應顏色 ────────────────────────────────────────────────
PARTIES = [
    {"name": "民進黨", "keyword": "民進黨", "color": "#1B9E47"},
    {"name": "國民黨", "keyword": "國民黨", "color": "#0046BA"},
    {"name": "民眾黨", "keyword": "民眾黨", "color": "#27B5CC"},
    {"name": "時代力量", "keyword": "時代力量", "color": "#FBBE01"},
    {"name": "台灣基進", "keyword": "台灣基進", "color": "#C8371D"},
    {"name": "親民黨",  "keyword": "親民黨",  "color": "#FF6600"},
]

WEEKS_DEFAULT = 2


def home(request):
    return render(request, "app_party_ranking/home.html")


@csrf_exempt
def api_get_party_ranking(request):
    """
    POST 參數：
        weeks : 1 / 2 / 3 / 4 / 6 / 8 / 12
        cate  : 全部 / 政治 / 國際 … （新聞類別）
    回傳 JSON：
    {
        "ranking": [
            {"name":"民進黨", "count":320, "color":"#1B9E47"}, ...
        ],
        "time_series": {
            "民進黨": [{"x":"2026-06-01","y":12}, ...],
            ...
        },
        "pie": [
            {"name":"民進黨","count":320,"color":"#1B9E47"}, ...
        ]
    }
    """
    if request.method != "POST":
        return JsonResponse({"error": "只接受 POST 請求"}, status=405)

    weeks = int(request.POST.get("weeks", WEEKS_DEFAULT))
    cate  = request.POST.get("cate", "全部")

    ranking     = []
    time_series = {}

    for party in PARTIES:
        keyword = party["keyword"]
        try:
            df = filter_dataFrame([keyword], "or", cate, weeks)
        except Exception as e:
            continue

        if df is None or len(df) == 0:
            count = 0
            ts    = []
        else:
            count = len(df)

            # 時間序列：依日期分組統計篇數
            if "date" in df.columns:
                date_col = "date"
            elif "pub_date" in df.columns:
                date_col = "pub_date"
            elif "created_at" in df.columns:
                date_col = "created_at"
            else:
                date_col = df.columns[0]   # fallback

            try:
                df["_date"] = df[date_col].astype(str).str[:10]
                daily = (
                    df.groupby("_date")
                    .size()
                    .reset_index(name="cnt")
                    .sort_values("_date")
                )
                ts = [
                    {"x": row["_date"], "y": int(row["cnt"])}
                    for _, row in daily.iterrows()
                ]
            except Exception:
                ts = []

        ranking.append({
            "name":  party["name"],
            "count": count,
            "color": party["color"],
        })
        time_series[party["name"]] = ts

    # 依聲量排序
    ranking.sort(key=lambda x: x["count"], reverse=True)

    return JsonResponse({
        "ranking":     ranking,
        "time_series": time_series,
        "pie":         ranking,   # 圓餅圖用同一份資料
    })