from django.urls import path
from . import views

app_name='app_pk_president'

urlpatterns = [
    path('', views.home, name='home'),
    path('api_get_pk_president_data/', views.api_get_pk_president_data),
]
