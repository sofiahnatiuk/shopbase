"""Storefront views. Public: browsing the catalog needs no account."""

from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, render
from django.views import View

from .forms import ProductFilterForm
from .models import Product
from .selectors import category_path, search_products

PRODUCTS_PER_PAGE = 24


class ProductListView(View):
    def get(self, request):
        form = ProductFilterForm(request.GET)
        if form.is_valid():
            products = search_products(form.to_query())
        else:
            # Invalid filters (say, a price typed as "abc") show the form errors and no
            # results, rather than silently ignoring part of what the customer asked for.
            products = Product.objects.none()
        # get_page() never raises: a page number that is too high or not a number shows
        # the last or first page instead of an error.
        page = Paginator(products, PRODUCTS_PER_PAGE).get_page(request.GET.get("page"))
        return render(request, "catalog/product_list.html", {"form": form, "page": page})


class ProductDetailView(View):
    def get(self, request, slug):
        product = get_object_or_404(
            Product.objects.select_related("category", "stock").prefetch_related("images"),
            slug=slug,
            is_active=True,
        )
        context = {"product": product, "breadcrumbs": category_path(product.category_id)}
        return render(request, "catalog/product_detail.html", context)
