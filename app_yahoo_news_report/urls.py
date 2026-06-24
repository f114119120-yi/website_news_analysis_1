from django.urls import path
from . import views

app_name = "app_yahoo_news_report"

urlpatterns = [
    path("",views.home,name="home"),
    path("api_get_yahoo_news_report/", views.api_get_yahoo_news_report, name="api_report"),
]