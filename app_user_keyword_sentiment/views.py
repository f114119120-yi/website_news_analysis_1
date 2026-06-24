from django.http import JsonResponse
from django.shortcuts import render
import pandas as pd
from datetime import datetime, timedelta
from django.views.decorators.csrf import csrf_exempt
import requests

# ─────────────────────────────────────────────
#  資料載入 (自己 Load 帶有情緒欄位的 df)
# ─────────────────────────────────────────────
def reload_df_data():
    global df
    # 讀取專門給情緒分析用、帶有 sentiment 欄位的 csv
    df = pd.read_csv('app_user_keyword_sentiment/dataset/processed_news_ckip.csv', sep='|')

# 啟動 Server 時立刻載入資料
reload_df_data()


# ─────────────────────────────────────────────
#  Views (API 視圖)
# ─────────────────────────────────────────────
def home(request):
    return render(request, 'app_user_keyword_sentiment/home.html')


@csrf_exempt
def api_get_userkey_sentiment_from_remote_api_through_backend(request):
    userkey = request.POST['userkey']
    cate    = request.POST['cate']
    cond    = request.POST['cond']
    weeks   = int(request.POST['weeks'])

    try:
        url_api_get_sentiment = "http://163.18.23.120:8000/userkeyword_senti/api_get_userkey_sentiment/"
        sentiment_data = {
            'userkey': userkey,
            'cate': cate,
            'cond': cond,
            'weeks': weeks
        }
        
        sentiment_response = requests.post(url_api_get_sentiment, data=sentiment_data, timeout=5)
        
        if sentiment_response.status_code == 200:
            print("由後端呼叫他處 API，取得情感分析數據成功!")
            return JsonResponse(sentiment_response.json())
        else:
            print(f"Sentiment API error: {sentiment_response.status_code}")
            return JsonResponse({'error': 'Failed to get sentiment analysis.'})
            
    except Exception as e:
        print(f"An unexpected error occurred while processing sentiment data: {e}")
        print("呼叫異常失敗，進行本地處理資料")
        return JsonResponse({'error': 'An internal error occurred while processing sentiment data.'}, status=500)


@csrf_exempt
def api_get_userkey_sentiment(request):
    userkey = request.POST['userkey']
    cate    = request.POST['cate']
    cond    = request.POST['cond']
    weeks   = int(request.POST['weeks'])
 
    query_keywords = userkey.split()
    
    # 這裡呼叫的是本檔案下方的 filter_dataFrame，使用的是本地帶有 sentiment 的 df
    df_query = filter_dataFrame(query_keywords, cond, cate, weeks)
    
    if len(df_query) == 0:
        return JsonResponse({'error': 'No results found for the given keywords.'})
    
    sentiCount, sentiPercnt = get_article_sentiment(df_query)
    freq_type = 'D' if weeks <= 4 else 'W'

    line_data_pos = get_daily_basis_sentiment_count(df_query, sentiment_type='pos', freq_type=freq_type)
    line_data_neg = get_daily_basis_sentiment_count(df_query, sentiment_type='neg', freq_type=freq_type)

    response = {
        'sentiCount': sentiCount,
        'data_pos':   line_data_pos,
        'data_neg':   line_data_neg,
    }
    return JsonResponse(response)


# ─────────────────────────────────────────────
#  共用工具函式 (Helper Functions)
# ─────────────────────────────────────────────
def filter_dataFrame(user_keywords, cond, cate, weeks):
    """
    注意：此函式使用的是本檔案上方載入的 global df
    """
    end_date   = df.date.max()
    start_date = (datetime.strptime(end_date, '%Y-%m-%d').date() - timedelta(weeks=weeks)).strftime('%Y-%m-%d')

    period_condition = (df.date >= start_date) & (df.date <= end_date)

    if cate == '全部':
        condition = period_condition
    else:
        condition = period_condition & (df.category == cate)

    if cond == 'and':
        condition = condition & df.content.apply(lambda text: all(qk in str(text) for qk in user_keywords))
    else:  # 'or'
        condition = condition & df.content.apply(lambda text: any(qk in str(text) for qk in user_keywords))

    return df[condition]


def get_article_sentiment(df_query):
    sentiCount  = {'Positive': 0, 'Negative': 0, 'Neutral': 0}
    sentiPercnt = {'Positive': 0, 'Negative': 0, 'Neutral': 0}
    numberOfArticle = len(df_query)
    
    for senti in df_query.sentiment:
        if float(senti) >= 0.6:
            sentiCount['Positive'] += 1
        elif float(senti) <= 0.4:
            sentiCount['Negative'] += 1
        else:
            sentiCount['Neutral'] += 1
            
    for polar in sentiCount:
        try:
            sentiPercnt[polar] = int(sentiCount[polar] / numberOfArticle * 100)
        except ZeroDivisionError:
            sentiPercnt[polar] = 0 
            
    return sentiCount, sentiPercnt


def get_daily_basis_sentiment_count(df_query, sentiment_type='pos', freq_type='D'):
    
    if sentiment_type == 'pos':
        lambda_function = lambda senti: 1 if float(senti) >= 0.6 else 0 
    elif sentiment_type == 'neg':
        lambda_function = lambda senti: 1 if float(senti) <= 0.4 else 0 
    elif sentiment_type == 'neutral':
        lambda_function = lambda senti: 1 if 0.4 < float(senti) < 0.6 else 0 
    else:
        return [] 
        
    freq_df = pd.DataFrame({
        'date_index': pd.to_datetime(df_query.date),
        'frequency':  [lambda_function(senti) for senti in df_query.sentiment]
    })
    
    freq_df_group = freq_df.groupby(pd.Grouper(key='date_index', freq=freq_type)).sum()
    freq_df_group.reset_index(inplace=True)
    
    xy_line_data = [
        {'x': date.strftime('%Y-%m-%d'), 'y': freq} 
        for date, freq in zip(freq_df_group.date_index, freq_df_group.frequency)
    ]
    return xy_line_data


print("app_userkey_sentiment was loaded!")