"""Checkout and the customer's order pages (login required, D9)."""

from typing import TYPE_CHECKING

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy, gettext_noop
from django.views import View

from apps.cart.selectors import get_cart_summary
from apps.inventory.exceptions import InsufficientStockError
from apps.payments.models import Payment

from .exceptions import (
    CheckoutError,
    CouponNotUsableError,
    OrderNotCancellableError,
    OrderNotPayableError,
)
from .forms import CheckoutForm, PayForm
from .models import Order
from .pricing import CouponRejection, quote
from .selectors import orders_for, orders_with_details, status_timeline
from .services import cancel_order, pay_order, place_order

if TYPE_CHECKING:
    # Only in the type stubs (dev dependency); the annotation below is a string.
    from django_stubs_ext import StrPromise

# Lazy: built at import time, translated when shown (in the customer's language).
COUPON_MESSAGES = {
    CouponRejection.NOT_FOUND: gettext_lazy("This coupon code does not exist."),
    CouponRejection.INACTIVE: gettext_lazy("This coupon is no longer active."),
    CouponRejection.NOT_STARTED: gettext_lazy("This coupon cannot be used yet."),
    CouponRejection.EXPIRED: gettext_lazy("This coupon has expired."),
    CouponRejection.BELOW_MINIMUM: gettext_lazy(
        "Your order is below this coupon's minimum amount."
    ),
}

ORDERS_PER_PAGE = 20


class CheckoutView(LoginRequiredMixin, View):
    template_name = "orders/checkout.html"

    def get(self, request):
        cart = get_cart_summary(request.user)
        if not cart.can_checkout:
            return redirect("cart:detail")
        form = CheckoutForm(user=request.user)
        return self._render(request, form, cart, quote(cart.subtotal))

    def post(self, request):
        cart = get_cart_summary(request.user)
        form = CheckoutForm(request.POST, user=request.user)
        if not form.is_valid():
            return self._render(request, form, cart, quote(cart.subtotal))

        if "check_coupon" in request.POST:
            # "Apply" only previews the price; nothing is reserved or saved.
            price = quote(cart.subtotal, form.cleaned_data["coupon_code"])
            if price.coupon_rejection:
                form.add_error("coupon_code", COUPON_MESSAGES[price.coupon_rejection])
            return self._render(request, form, cart, price)

        try:
            order = place_order(request.user, form.to_command())
        except CouponNotUsableError as error:
            form.add_error("coupon_code", COUPON_MESSAGES[error.rejection])
            return self._render(request, form, cart, quote(cart.subtotal))
        except InsufficientStockError:
            messages.error(request, _("Some products sold out while you were checking out."))
            return redirect("cart:detail")
        except CheckoutError as error:
            messages.error(request, str(error))
            return redirect("cart:detail")
        messages.success(
            request,
            _("Order %(number)s placed. Your items are reserved while you pay.")
            % {"number": order.number},
        )
        return redirect("orders:detail", number=order.number)

    def _render(self, request, form, cart, price):
        context = {"form": form, "cart": cart, "price": price}
        return render(request, self.template_name, context)


class OrderListView(LoginRequiredMixin, View):
    def get(self, request):
        page = Paginator(orders_for(request.user), ORDERS_PER_PAGE).get_page(
            request.GET.get("page")
        )
        return render(request, "orders/order_list.html", {"page": page})


class OrderDetailView(LoginRequiredMixin, View):
    def get(self, request, number):
        order = get_object_or_404(orders_with_details(request.user), number=number)
        context = {
            "order": order,
            "timeline": status_timeline(order),
            "can_cancel": order.status == Order.Status.PENDING_PAYMENT,
            "pay_form": PayForm() if order.status == Order.Status.PENDING_PAYMENT else None,
        }
        return render(request, "orders/order_detail.html", context)


class CancelOrderView(LoginRequiredMixin, View):
    http_method_names = ["post"]

    def post(self, request, number):
        order = get_object_or_404(Order, user=request.user, number=number)
        try:
            cancel_order(
                order, reason=gettext_noop("Cancelled by the customer"), actor=request.user
            )
        except OrderNotCancellableError:
            messages.error(request, _("This order can no longer be cancelled."))
        else:
            messages.success(request, _("The order has been cancelled."))
        return redirect("orders:detail", number=number)


PAYMENT_MESSAGES: "dict[str, tuple[int, StrPromise]]" = {
    Payment.Status.SUCCEEDED: (messages.SUCCESS, gettext_lazy("Payment received. Thank you!")),
    Payment.Status.DECLINED: (
        messages.ERROR,
        gettext_lazy(
            "The payment was declined. Your items stay reserved: try again or use another method."
        ),
    ),
    Payment.Status.FAILED: (
        messages.ERROR,
        gettext_lazy("The payment service did not respond. Nothing was charged; please try again."),
    ),
    Payment.Status.REFUNDED: (
        messages.WARNING,
        gettext_lazy(
            "Your payment arrived after the order could no longer be completed, so it was "
            "refunded in full."
        ),
    ),
}


class PayOrderView(LoginRequiredMixin, View):
    http_method_names = ["post"]

    def post(self, request, number):
        order = get_object_or_404(Order, user=request.user, number=number)
        form = PayForm(request.POST)
        if not form.is_valid():
            messages.error(request, _("Choose a payment method."))
            return redirect("orders:detail", number=number)
        try:
            result = pay_order(order, form.to_command())
        except OrderNotPayableError:
            messages.error(request, _("This order cannot be paid any more."))
        else:
            level, text = PAYMENT_MESSAGES.get(
                result.status,
                (messages.WARNING, gettext_lazy("The payment is still being processed.")),
            )
            messages.add_message(request, level, text)
        return redirect("orders:detail", number=number)
