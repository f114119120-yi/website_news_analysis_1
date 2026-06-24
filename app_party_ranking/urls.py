from django.urls import path
from . import views

app_name = "app_party_ranking"

urlpatterns = [
    path("",                       views.home,                  name="home"),
    path("api_get_party_ranking/", views.api_get_party_ranking, name="api_ranking"),
]