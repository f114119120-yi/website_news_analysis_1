"""
URL configuration for website_configs project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.0/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path
from django.urls import include
from django.shortcuts import render   # ← 加這行

# ── 首頁 view（直接定義在這裡）── 
def home_view(request):               # ← 加這個函式
    return render(request, 'home.html')

urlpatterns = [

    path('', home_view, name='home'),                              # ← 改這行

    # top keywords
    path('topword/', include('app_top_keyword.urls')),
    
    # app top persons
    path('topperson/', include('app_top_person.urls')),

    # user keyword analysis
    path('userkeyword/', include('app_user_keyword.urls')),

    #volume pk
    path('pk/',include('app_pk.urls')),

    # user keyword sentiment 
    path('userkeyword_senti/', include('app_user_keyword_sentiment.urls')),

    #full text search and associated keyword display using db
    path('userkeyword_db/', include('app_user_keyword_db.urls')),

     # top k person using db
    path('topperson_db/', include('app_top_person_db.urls')),

    #admin 後台資料庫管理
    path('admin/', admin.site.urls),
 
    # user keyword report with llm
    path('userkeyword_report/', include('app_user_keyword_llm_report.urls')),
    
    # correlation
    path('correlation/', include('app_correlation_analysis.urls')),
    
    # Yahoo comment sentiment
    path("comment_sentiment/", include("app_comment_sentiment.urls")),    

    #daily news analyze
    path('yahoo_news_report/', include('app_yahoo_news_report.urls')),

    # taipei mayor election
    path('presidentpk/', include('app_pk_president.urls')), 
    
    # app shih chung chen
    path('scchen/', include('app_scchen.urls')),

    path('party_ranking/', include('app_party_ranking.urls')),
]
