from django.urls import path

from . import views

app_name = "reports"

urlpatterns = [
    path("", views.sales_report, name="sales"),
    path("top-products/", views.top_products_report, name="top_products"),
    path("low-stock/", views.low_stock_report, name="low_stock"),
]
