from django.shortcuts import render
from django.views.decorators.csrf import csrf_exempt
from django.http import JsonResponse
from django.db.models import Q, Max

from datetime import datetime, timedelta
from collections import Counter
import itertools
import re
import pandas as pd

# ── DB 版本：匯入 Model ───────────────────────────────────────────────────
from .models import NewsData

# ── 借用其他 app 的分析函式（與 DB 版相同） ──────────────────────────────
from app_user_keyword_association.views import (
    get_title_link_topk,
    get_related_word_clouddata,
    get_same_para,
)
from app_user_keyword_sentiment.views import get_article_sentiment

# ─────────────────────────────────────────────────────────────────────────
#  常數設定
# ─────────────────────────────────────────────────────────────────────────
news_categories = ['全部', '國際', '國內', '政治', '公共政策', '醫療健康', '藝文']

# 共現詞分析時，排除這些無意義的詞
STOPWORDS = {
    '的', '了', '在', '是', '我', '有', '和', '就', '不', '人', '都', '一',
    '一個', '上', '也', '很', '到', '說', '要', '去', '你', '會', '著', '沒有',
    '看', '好', '自己', '這', '那', '後', '大', '中', '他', '她', '它',
    '我們', '他們', '對', '可以', '如果', '但是', '因此', '所以', '已經',
}


# ─────────────────────────────────────────────────────────────────────────
#  核心工具：ORM 查詢 → DataFrame
#  ★ 唯一改動處：把 CSV filter_dataFrame 換成 ORM 版本
# ─────────────────────────────────────────────────────────────────────────
def filter_dataFrame(user_keywords, cond, cate, weeks):
    """
    從資料庫查詢，回傳 pandas DataFrame。
    欄位與原 CSV 相同：date, category, title, content, link, photo_link,
                        top_key_freq, sentiment, ckip_ws（若有）
    """
    # 1. 取資料庫最新日期，計算起始日期
    latest = NewsData.objects.aggregate(max_date=Max('date'))['max_date']
    if latest is None:
        return pd.DataFrame()

    start_date = latest - timedelta(weeks=weeks)

    # 2. 日期範圍過濾
    queryset = NewsData.objects.filter(
        date__gte=start_date,
        date__lte=latest,
    )

    # 3. 類別過濾
    if cate != '全部':
        queryset = queryset.filter(category=cate)

    # 4. 關鍵詞 AND / OR 過濾
    if cond == 'and':
        for kw in user_keywords:
            queryset = queryset.filter(content__contains=kw)
    else:  # 'or'
        q_obj = Q()
        for kw in user_keywords:
            q_obj |= Q(content__contains=kw)
        queryset = queryset.filter(q_obj)

    # 5. 轉換為 DataFrame（欄位對應原 CSV）
    if not queryset.exists():
        return pd.DataFrame()

    # values() 欄位依照你的 Model 欄位名稱調整
    fields = ['date', 'category', 'title', 'content',
              'link', 'photo_link', 'top_key_freq', 'sentiment']

    # 若 Model 有 ckip_ws 欄位，一併取出
    model_fields = [f.name for f in NewsData._meta.get_fields()]
    if 'ckip_ws' in model_fields:
        fields.append('ckip_ws')

    df = pd.DataFrame(list(queryset.values(*fields)))

    # date 欄位轉為字串（與原 CSV 格式一致，方便後續處理）
    if 'date' in df.columns:
        df['date'] = pd.to_datetime(df['date']).dt.strftime('%Y-%m-%d')
    
    print(f"查詢結果筆數：{len(df)}")   # ← 加這行
    return df


# ─────────────────────────────────────────────────────────────────────────
#  Views
# ─────────────────────────────────────────────────────────────────────────
def home(request):
    return render(request, 'app_user_keyword_db/home.html')


# ─────────────────────────────────────────────────────────────────────────
#  API 1：熱門程度查詢（原有功能保留）
# ─────────────────────────────────────────────────────────────────────────
@csrf_exempt
def api_get_userkey_data(request):
    """
    對應原 DB 版的 api_get_userkey_data，
    同時保留 CSV 版的 key_occurrence_cat / key_freq_cat / key_time_freq。
    """
    userkey = request.POST.get('userkey', '')
    cate    = request.POST.get('cate', '全部')
    cond    = request.POST.get('cond', 'or')
    weeks   = int(request.POST.get('weeks', 2))
    key     = userkey.split()

    df_query = filter_dataFrame(key, cond, cate, weeks)

    if df_query.empty:
        return JsonResponse({'error': 'No results found for the given keywords.'})

    # ── 原 CSV 版的分析 ──────────────────────────────────────────────
    key_freq_cat, key_occurrence_cat = count_keyword(df_query, key)
    key_time_freq = get_keyword_time_based_freq(df_query)

    # ── 原 DB 版額外的分析（借用其他 app 函式） ───────────────────────
    try:
        newslinks    = get_title_link_topk(df_query, k=10)
        _, clouddata = get_related_word_clouddata(df_query)
        same_para    = get_same_para(df_query, key, cond, k=6)
    except Exception:
        newslinks = clouddata = same_para = []

    try:
        sentiCount, _ = get_article_sentiment(df_query)
    except Exception:
        sentiCount = {}

    return JsonResponse({
        # CSV 版原有
        'key_occurrence_cat': key_occurrence_cat,
        'key_freq_cat':       key_freq_cat,
        'key_time_freq':      key_time_freq,
        # DB 版額外
        'newslinks':          newslinks,
        'same_paragraph':     same_para,
        'clouddata':          clouddata,
        'num_articles':       len(df_query),
        'sentiCount':         sentiCount,
    })


# 保留原 CSV 版的名稱，供 app_user_keyword_llm_report 等外部呼叫
@csrf_exempt
def api_get_top_userkey(request):
    return api_get_userkey_data(request)


# ─────────────────────────────────────────────────────────────────────────
#  API 2：共現詞網絡分析（CSV 版功能，資料來源改為 ORM）
# ─────────────────────────────────────────────────────────────────────────
@csrf_exempt
def api_get_coword(request):
    """
    接收：userkey, cate, cond, weeks, topn（預設 12）
    回傳：nodes, links（供前端畫關係網絡圖）
    """
    userkey = request.POST.get('userkey', '')
    cate    = request.POST.get('cate', '全部')
    cond    = request.POST.get('cond', 'or')
    weeks   = int(request.POST.get('weeks', 4))
    topn    = int(request.POST.get('topn', 12))
    key     = userkey.split()

    if not key:
        return JsonResponse({'error': 'No keywords provided.'})

    df_query = filter_dataFrame(key, cond, cate, weeks)

    if df_query.empty:
        return JsonResponse({'error': 'No results found for the given keywords.'})

    # ── 計算共現詞 ───────────────────────────────────────────────────
    ws_col = 'ckip_ws' if 'ckip_ws' in df_query.columns else 'content'
    coword_counter = Counter()

    for _, row in df_query.iterrows():
        text = str(row[ws_col])

        if ws_col == 'ckip_ws':
            tokens = [t.strip() for t in re.split(r'[\s,]+', text) if t.strip()]
        else:
            tokens = re.findall(r'[\u4e00-\u9fff]{2,6}', text)

        tokens = [
            t for t in tokens
            if t not in STOPWORDS and t not in key and len(t) >= 2
        ]

        for token in set(tokens):
            coword_counter[token] += 1

    if not coword_counter:
        return JsonResponse({'error': 'No co-occurring words found.'})

    top_cowords      = coword_counter.most_common(topn)
    max_count        = top_cowords[0][1] if top_cowords else 1
    strong_threshold = top_cowords[len(top_cowords) // 3][1] if len(top_cowords) > 2 else 0

    # ── 建立 nodes ───────────────────────────────────────────────────
    nodes = []
    for q in key:
        nodes.append({'id': q, 'label': q, 'group': 'query', 'size': 22})

    for word, count in top_cowords:
        size  = 10 + round((count / max_count) * 12)
        group = 'strong' if count >= strong_threshold else 'weak'
        nodes.append({'id': word, 'label': word, 'group': group, 'size': size})

    # ── 建立 links ───────────────────────────────────────────────────
    links = []

    # 查詢詞 → 共現詞
    for q in key:
        for word, count in top_cowords:
            links.append({'source': q, 'target': word, 'weight': count})

    # 共現詞兩兩之間
    top_words_set = {w for w, _ in top_cowords}
    pair_counter  = Counter()

    for _, row in df_query.iterrows():
        text = str(row[ws_col])
        if ws_col == 'ckip_ws':
            tokens = [t.strip() for t in re.split(r'[\s,]+', text) if t.strip()]
        else:
            tokens = re.findall(r'[\u4e00-\u9fff]{2,6}', text)

        present = top_words_set & set(tokens)
        for a, b in itertools.combinations(sorted(present), 2):
            pair_counter[(a, b)] += 1

    for (a, b), count in pair_counter.items():
        if count > 1:
            links.append({'source': a, 'target': b, 'weight': count})

    return JsonResponse({'nodes': nodes, 'links': links})


# ─────────────────────────────────────────────────────────────────────────
#  API 3：關鍵詞 PK 比較（CSV 版功能，資料來源改為 ORM）
# ─────────────────────────────────────────────────────────────────────────
@csrf_exempt
def api_get_pk(request):
    """
    接收：kw_a, kw_b, cate, weeks
    回傳：兩個關鍵詞的時間趨勢、總次數、報導篇數
    """
    kw_a  = request.POST.get('kw_a', '').strip()
    kw_b  = request.POST.get('kw_b', '').strip()
    cate  = request.POST.get('cate', '全部')
    weeks = int(request.POST.get('weeks', 4))

    if not kw_a or not kw_b:
        return JsonResponse({'error': 'Please provide two keywords.'})
    if kw_a == kw_b:
        return JsonResponse({'error': 'Keywords must be different.'})

    df_a = filter_dataFrame([kw_a], 'or', cate, weeks)
    df_b = filter_dataFrame([kw_b], 'or', cate, weeks)

    def compute_stats(df_q, keyword):
        if df_q.empty:
            return 0, 0, []
        total = int(df_q['content'].apply(
            lambda text: len(re.findall(keyword, str(text), re.I))
        ).sum())
        articles  = len(df_q)
        time_freq = get_keyword_time_based_freq(df_q)
        return total, articles, time_freq

    total_a, articles_a, time_freq_a = compute_stats(df_a, kw_a)
    total_b, articles_b, time_freq_b = compute_stats(df_b, kw_b)

    time_freq_a, time_freq_b = align_time_series(time_freq_a, time_freq_b)

    return JsonResponse({
        'kw_a':        kw_a,
        'kw_b':        kw_b,
        'time_freq_a': time_freq_a,
        'time_freq_b': time_freq_b,
        'total_a':     total_a,
        'total_b':     total_b,
        'articles_a':  articles_a,
        'articles_b':  articles_b,
    })


# ─────────────────────────────────────────────────────────────────────────
#  共用工具函式（與 CSV 版完全相同，不需修改）
# ─────────────────────────────────────────────────────────────────────────
def count_keyword(df_query, query_keywords):
    """統計各類別的關鍵詞出現次數與文章篇數"""
    cate_occurrence = {cate: 0 for cate in news_categories}
    cate_freq       = {cate: 0 for cate in news_categories}

    for _, row in df_query.iterrows():
        cate_occurrence[row.category] += 1
        cate_occurrence['全部']       += 1

        freq = sum(
            len(re.findall(keyword, str(row.content), re.I))
            for keyword in query_keywords
        )
        cate_freq[row.category] += freq
        cate_freq['全部']       += freq

    return cate_freq, cate_occurrence


def get_keyword_time_based_freq(df_query):
    """產生每日報導篇數的時間序列，供折線圖使用"""
    date_samples = df_query.date
    query_freq   = pd.DataFrame({
        'date_index': pd.to_datetime(date_samples),
        'freq':       [1] * len(df_query),
    })
    data      = query_freq.groupby(pd.Grouper(key='date_index', freq='D')).sum()
    time_data = []
    for i, idx in enumerate(data.index):
        time_data.append({'x': idx.strftime('%Y-%m-%d'), 'y': int(data.iloc[i].freq)})
    return time_data


def align_time_series(series_a, series_b):
    """讓兩組時間序列涵蓋相同的日期範圍，缺少的日期補 y=0"""
    if not series_a and not series_b:
        return [], []

    dict_a    = {p['x']: p['y'] for p in series_a}
    dict_b    = {p['x']: p['y'] for p in series_b}
    all_dates = sorted(set(dict_a.keys()) | set(dict_b.keys()))

    aligned_a = [{'x': d, 'y': dict_a.get(d, 0)} for d in all_dates]
    aligned_b = [{'x': d, 'y': dict_b.get(d, 0)} for d in all_dates]

    return aligned_a, aligned_b


print("app_user_keyword_db was loaded!")