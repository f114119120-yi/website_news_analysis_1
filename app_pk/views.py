from django.shortcuts import render
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from app_user_keyword.views import (
    filter_dataFrame,
    get_keyword_time_based_freq,
    align_time_series,
)
import re


def home(request):
    return render(request, 'app_pk/home.html')


@csrf_exempt
def api_get_pk(request):
    kw_a  = request.POST.get('kw_a', '').strip()
    kw_b  = request.POST.get('kw_b', '').strip()
    cate  = request.POST.get('cate', '全部')
    weeks = int(request.POST.get('weeks', 4))

    if not kw_a or not kw_b:
        return JsonResponse({'error': '請提供兩個關鍵詞。'})
    if kw_a == kw_b:
        return JsonResponse({'error': '兩個關鍵詞不能相同。'})

    df_a = filter_dataFrame([kw_a], 'or', cate, weeks)
    df_b = filter_dataFrame([kw_b], 'or', cate, weeks)

    def compute_stats(df_q, keyword):
        if len(df_q) == 0:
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