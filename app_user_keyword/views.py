from django.shortcuts import render
import pandas as pd
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from datetime import datetime, timedelta
from collections import Counter
import itertools
import re


# ─────────────────────────────────────────────
#  資料載入
# ─────────────────────────────────────────────
def reload_df_data():
    global df
    df = pd.read_csv('app_user_keyword/dataset/processed_news_ckip.csv', sep='|')

reload_df_data()

news_categories = ['全部', '國際', '國內', '政治', '公共政策', '醫療健康', '藝文']

# 共現詞分析時，排除這些無意義的詞
STOPWORDS = {
    '的', '了', '在', '是', '我', '有', '和', '就', '不', '人', '都', '一',
    '一個', '上', '也', '很', '到', '說', '要', '去', '你', '會', '著', '沒有',
    '看', '好', '自己', '這', '那', '後', '大', '中', '他', '她', '它',
    '我們', '他們', '對', '可以', '如果', '但是', '因此', '所以', '已經',
}


# ─────────────────────────────────────────────
#  Views
# ─────────────────────────────────────────────
def home(request):
    return render(request, 'app_user_keyword/home.html')


# ─────────────────────────────────────────────
#  原有 API：熱門程度查詢
# ─────────────────────────────────────────────
@csrf_exempt
def api_get_top_userkey(request):
    userkey = request.POST['userkey']
    cate    = request.POST['cate']
    cond    = request.POST['cond']
    weeks   = int(request.POST['weeks'])
    key     = userkey.split()

    df_query = filter_dataFrame(key, cond, cate, weeks)

    if len(df_query) == 0:
        return JsonResponse({'error': 'No results found for the given keywords.'})

    key_freq_cat, key_occurrence_cat = count_keyword(df_query, key)
    key_time_freq = get_keyword_time_based_freq(df_query)

    response = {
        'key_occurrence_cat': key_occurrence_cat,
        'key_freq_cat':       key_freq_cat,
        'key_time_freq':      key_time_freq,
    }
    return JsonResponse(response)


# ─────────────────────────────────────────────
#  ★ 新 API (1)：關鍵詞關聯分析（共現詞網絡）
# ─────────────────────────────────────────────
@csrf_exempt
def api_get_coword(request):
    """
    接收：userkey, cate, cond, weeks, topn（共現詞數量，預設 12）
    回傳：
        nodes  → [{ id, label, group, size }, ...]
        links  → [{ source, target, weight }, ...]

    group 值：
        'query'  → 使用者輸入的查詢詞（藍色大節點）
        'strong' → 共現次數排名前 1/3（綠色）
        'weak'   → 其餘（紫色）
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

    if len(df_query) == 0:
        return JsonResponse({'error': 'No results found for the given keywords.'})

    # ── 計算共現詞 ──────────────────────────────
    # 使用 ckip 分詞結果欄位（預設欄名為 'ckip_ws'）
    # 若你的欄名不同，請在下方改為對應欄名
    ws_col = 'ckip_ws' if 'ckip_ws' in df_query.columns else 'content'

    coword_counter = Counter()

    for _, row in df_query.iterrows():
        text = str(row[ws_col])

        # 若是分詞結果（以空格或逗號分隔），直接切割；否則以字元切割
        if ws_col == 'ckip_ws':
            tokens = [t.strip() for t in re.split(r'[\s,]+', text) if t.strip()]
        else:
            # fallback：以 2-6 字的詞組作為候選詞
            tokens = re.findall(r'[\u4e00-\u9fff]{2,6}', text)

        # 過濾停用詞與查詢詞本身
        tokens = [t for t in tokens if t not in STOPWORDS and t not in key and len(t) >= 2]

        # 統計：每篇文章中，每個候選詞出現次數（occurrence）
        for token in set(tokens):        # set 避免同篇重複計數
            coword_counter[token] += 1

    if not coword_counter:
        return JsonResponse({'error': 'No co-occurring words found.'})

    # 取 Top-N 共現詞
    top_cowords = coword_counter.most_common(topn)
    max_count   = top_cowords[0][1] if top_cowords else 1

    # 強弱分界：前 1/3 為 strong
    strong_threshold = top_cowords[len(top_cowords) // 3][1] if len(top_cowords) > 2 else 0

    # ── 建立 nodes ──────────────────────────────
    nodes = []

    # 查詢詞節點（可能有多個）
    for q in key:
        nodes.append({
            'id':    q,
            'label': q,
            'group': 'query',
            'size':  22,
        })

    # 共現詞節點
    for word, count in top_cowords:
        size  = 10 + round((count / max_count) * 12)  # 10 ~ 22
        group = 'strong' if count >= strong_threshold else 'weak'
        nodes.append({
            'id':    word,
            'label': word,
            'group': group,
            'size':  size,
        })

    # ── 建立 links ──────────────────────────────
    links = []

    # 查詢詞 → 每個共現詞
    for q in key:
        for word, count in top_cowords:
            links.append({
                'source': q,
                'target': word,
                'weight': count,
            })

    # 共現詞之間的關聯（兩兩共現於同一篇文章）
    # 僅統計 Top-N 詞兩兩之間的共現篇數
    top_words_set = {w for w, _ in top_cowords}
    pair_counter  = Counter()

    for _, row in df_query.iterrows():
        text   = str(row[ws_col])
        if ws_col == 'ckip_ws':
            tokens = [t.strip() for t in re.split(r'[\s,]+', text) if t.strip()]
        else:
            tokens = re.findall(r'[\u4e00-\u9fff]{2,6}', text)

        # 只保留在 Top-N 中的詞
        present = top_words_set & set(tokens)
        for a, b in itertools.combinations(sorted(present), 2):
            pair_counter[(a, b)] += 1

    # 取共現次數 > 1 的詞對加入 links（避免圖太雜亂）
    for (a, b), count in pair_counter.items():
        if count > 1:
            links.append({
                'source': a,
                'target': b,
                'weight': count,
            })

    return JsonResponse({'nodes': nodes, 'links': links})


# ─────────────────────────────────────────────
#  ★ 新 API (2)：關鍵詞 PK 比較
# ─────────────────────────────────────────────
@csrf_exempt
def api_get_pk(request):
    """
    接收：kw_a, kw_b, cate, weeks
    回傳：
        kw_a, kw_b           → 兩個關鍵詞
        time_freq_a/b        → [{x:'YYYY-MM-DD', y:N}, ...]  每日出現篇數
        total_a/b            → 總出現次數（word frequency）
        articles_a/b         → 相關報導篇數（article occurrence）
    """
    kw_a  = request.POST.get('kw_a', '').strip()
    kw_b  = request.POST.get('kw_b', '').strip()
    cate  = request.POST.get('cate', '全部')
    weeks = int(request.POST.get('weeks', 4))

    if not kw_a or not kw_b:
        return JsonResponse({'error': 'Please provide two keywords.'})
    if kw_a == kw_b:
        return JsonResponse({'error': 'Keywords must be different.'})

    # 分別篩選兩個關鍵詞的資料（條件皆用 or 單詞搜尋，cond 固定 'or'）
    df_a = filter_dataFrame([kw_a], 'or', cate, weeks)
    df_b = filter_dataFrame([kw_b], 'or', cate, weeks)

    # ── 計算各項指標 ────────────────────────────
    def compute_stats(df_q, keyword):
        if len(df_q) == 0:
            return 0, 0, []

        # 總提及次數（word frequency）
        total = int(df_q['content'].apply(
            lambda text: len(re.findall(keyword, str(text), re.I))
        ).sum())

        # 報導篇數（occurrence）
        articles = len(df_q)

        # 每日趨勢（篇數）
        time_freq = get_keyword_time_based_freq(df_q)

        return total, articles, time_freq

    total_a, articles_a, time_freq_a = compute_stats(df_a, kw_a)
    total_b, articles_b, time_freq_b = compute_stats(df_b, kw_b)

    # 確保兩組時間序列長度一致（以較長者為基準，補 0）
    time_freq_a, time_freq_b = align_time_series(time_freq_a, time_freq_b)

    response = {
        'kw_a':        kw_a,
        'kw_b':        kw_b,
        'time_freq_a': time_freq_a,
        'time_freq_b': time_freq_b,
        'total_a':     total_a,
        'total_b':     total_b,
        'articles_a':  articles_a,
        'articles_b':  articles_b,
    }
    return JsonResponse(response)


# ─────────────────────────────────────────────
#  共用工具函式
# ─────────────────────────────────────────────
def filter_dataFrame(user_keywords, cond, cate, weeks):
    end_date   = df.date.max()
    start_date = (
        datetime.strptime(end_date, '%Y-%m-%d').date() - timedelta(weeks=weeks)
    ).strftime('%Y-%m-%d')

    period_condition = (df.date >= start_date) & (df.date <= end_date)

    if cate == '全部':
        condition = period_condition
    else:
        condition = period_condition & (df.category == cate)

    if cond == 'and':
        condition = condition & df.content.apply(
            lambda text: all(qk in str(text) for qk in user_keywords)
        )
    else:  # 'or'
        condition = condition & df.content.apply(
            lambda text: any(qk in str(text) for qk in user_keywords)
        )

    return df[condition]


def count_keyword(df_query, query_keywords):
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
    """
    讓兩組時間序列涵蓋相同的日期範圍，缺少的日期補 y=0。
    """
    if not series_a and not series_b:
        return [], []

    # 建立日期 → y 的 dict
    dict_a = {p['x']: p['y'] for p in series_a}
    dict_b = {p['x']: p['y'] for p in series_b}

    # 取聯集日期並排序
    all_dates = sorted(set(dict_a.keys()) | set(dict_b.keys()))

    aligned_a = [{'x': d, 'y': dict_a.get(d, 0)} for d in all_dates]
    aligned_b = [{'x': d, 'y': dict_b.get(d, 0)} for d in all_dates]

    return aligned_a, aligned_b


print("app_user_keyword was loaded!")