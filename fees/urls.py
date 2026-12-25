from django.urls import path

from . import views

app_name = 'fees'

urlpatterns = [
    path('invoices/', views.invoice_list, name='invoice_list'),
    path('invoices/new/', views.invoice_create, name='invoice_create'),
    path('invoices/bulk/', views.invoice_bulk_create, name='invoice_bulk_create'),
    path('invoices/<int:pk>/cancel/', views.invoice_cancel, name='invoice_cancel'),
    path('invoices/<int:pk>/', views.invoice_detail, name='invoice_detail'),
    path('invoices/<int:pk>/print/', views.invoice_print, name='invoice_print'),
    path('fee-structures/lookup/', views.fee_structure_lookup, name='fee_structure_lookup'),
]
