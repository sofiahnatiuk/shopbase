from django.urls import path

from . import views

app_name = "catalog"

urlpatterns = [
    path("", views.ProductListView.as_view(), name="product_list"),
    # <str:slug>, not <slug:slug>: the slug converter only accepts ASCII, and product
    # slugs may contain Cyrillic letters.
    path("<str:slug>/", views.ProductDetailView.as_view(), name="product_detail"),
]
