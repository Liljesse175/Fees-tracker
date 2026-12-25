from django.urls import path

from . import views

app_name = 'payments'

urlpatterns = [
    path('', views.payment_list, name='list'),
    path('new/', views.payment_create, name='create'),
    path('invoice-options/', views.invoice_options, name='invoice_options'),
    path('hubtel/start/', views.hubtel_start, name='hubtel_start'),
    path('hubtel/callback/', views.hubtel_callback, name='hubtel_callback'),
    path('hubtel/return/', views.hubtel_return, name='hubtel_return'),
    path('<int:pk>/hubtel/verify/', views.hubtel_reconcile, name='hubtel_reconcile'),
    path('<int:pk>/', views.payment_detail, name='detail'),
    path('<int:pk>/reverse/', views.payment_reverse, name='reverse'),
]
