"""Cart pages. Every change is a POST followed by a redirect, so reloading never repeats it."""

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.views import redirect_to_login
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views import View
from django.views.generic import TemplateView

from apps.catalog.models import Product

from .exceptions import (
    CartItemNotFoundError,
    CartLimitError,
    NotEnoughStockError,
    ProductUnavailableError,
)
from .forms import AddToCartForm, UpdateQuantityForm
from .selectors import get_cart_summary
from .services import add_to_cart, remove_from_cart, set_quantity


def _error_message(error) -> str:
    if isinstance(error, NotEnoughStockError):
        if error.available <= 0:
            return _("Sorry, this product is out of stock.")
        return _("Sorry, only %(available)d left in stock.") % {"available": error.available}
    if isinstance(error, CartLimitError):
        return _("You can order at most %(limit)d of one product.") % {"limit": error.limit}
    if isinstance(error, CartItemNotFoundError):
        return _("This product is not in your cart.")
    return _("This product is not available.")


CART_ERRORS = (ProductUnavailableError, CartItemNotFoundError, NotEnoughStockError, CartLimitError)


class CartView(LoginRequiredMixin, TemplateView):
    template_name = "cart/cart.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["cart"] = get_cart_summary(self.request.user)
        context["cart_max_quantity"] = settings.CART_MAX_QUANTITY
        return context


class AddToCartView(View):
    http_method_names = ["post"]

    def post(self, request, product_id):
        product = get_object_or_404(Product, pk=product_id, is_active=True)
        product_url = reverse("catalog:product_detail", args=[product.slug])
        if not request.user.is_authenticated:
            # Back to the product page after login, not to this POST-only address.
            return redirect_to_login(product_url)

        form = AddToCartForm(request.POST)
        if not form.is_valid():
            messages.error(request, _("Enter a quantity between 1 and the limit shown."))
            return redirect(product_url)
        try:
            add_to_cart(request.user, form.to_command(product.pk))
        except CART_ERRORS as error:
            messages.error(request, _error_message(error))
            return redirect(product_url)
        messages.success(request, _("Added to your cart."))
        return redirect(product_url)


class UpdateCartItemView(LoginRequiredMixin, View):
    http_method_names = ["post"]

    def post(self, request, product_id):
        form = UpdateQuantityForm(request.POST)
        if not form.is_valid():
            messages.error(request, _("Enter a valid quantity."))
            return redirect("cart:detail")
        try:
            set_quantity(request.user, form.to_command(product_id))
        except CART_ERRORS as error:
            messages.error(request, _error_message(error))
        else:
            messages.success(request, _("Your cart has been updated."))
        return redirect("cart:detail")


class RemoveCartItemView(LoginRequiredMixin, View):
    http_method_names = ["post"]

    def post(self, request, product_id):
        remove_from_cart(request.user, product_id)
        messages.success(request, _("The product has been removed from your cart."))
        return redirect("cart:detail")
