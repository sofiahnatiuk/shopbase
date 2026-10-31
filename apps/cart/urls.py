from django.urls import path

from . import views

app_name = "cart"

urlpatterns = [
    path("", views.CartView.as_view(), name="detail"),
    path("add/<int:product_id>/", views.AddToCartView.as_view(), name="add"),
    path("items/<int:product_id>/", views.UpdateCartItemView.as_view(), name="update"),
    path("items/<int:product_id>/remove/", views.RemoveCartItemView.as_view(), name="remove"),
]
