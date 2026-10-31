from django.utils.functional import SimpleLazyObject

from .selectors import cart_item_count


def cart(request):
    """``cart_item_count`` for the header.

    Lazy: the query runs only when a template actually uses the value, and only for
    logged-in customers (D9: anonymous visitors have no cart).
    """
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}
    return {"cart_item_count": SimpleLazyObject(lambda: cart_item_count(user))}
