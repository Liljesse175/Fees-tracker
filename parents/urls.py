from django.urls import path

from . import views

app_name = 'parents'

urlpatterns = [
    path('', views.dashboard, name='dashboard'),
    path('invoices/', views.invoice_list, name='invoice_list'),
    path('invoices/<int:pk>/', views.invoice_detail, name='invoice_detail'),
    path('invoices/<int:pk>/pay/', views.start_hubtel_payment, name='start_hubtel_payment'),
    path('hubtel/return/', views.hubtel_return, name='hubtel_return'),
    path('payments/', views.payment_history, name='payment_history'),
    path('payments/start/', views.payment_start, name='payment_start'),
    path('receipts/<int:pk>/', views.receipt, name='receipt'),
    path('notifications/', views.notification_list, name='notifications'),
    path('notifications/<int:pk>/read/', views.notification_read, name='notification_read'),
    path('profile/', views.profile, name='profile'),
]
