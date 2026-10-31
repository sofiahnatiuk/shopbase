from django import template

from apps.cart.forms import AddToCartForm
from apps.inventory.templatetags.stock import available_units

register = template.Library()


@register.inclusion_tag("cart/_add_to_cart.html", takes_context=True)
def add_to_cart(context, product):
    """The "Add to cart" form for a product page, or a login link for visitors (D9).

    Kept in the cart app so catalog templates need no knowledge of cart URLs or forms.
    """
    request = context["request"]
    return {
        "product": product,
        "form": AddToCartForm(),
        "in_stock": available_units(product) > 0,
        "logged_in": request.user.is_authenticated,
        "login_next": request.get_full_path(),
        "csrf_token": context.get("csrf_token"),
    }
