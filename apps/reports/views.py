"""Staff-only report pages (D10), in the admin's look, each also downloadable as CSV."""

import csv
from functools import wraps

from django.conf import settings
from django.contrib import admin
from django.contrib.admin.views.decorators import staff_member_required
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import render
from django.utils.translation import gettext_lazy as _

from .forms import ReportRangeForm
from .queries import daily_sales, low_stock, summarize, top_products


def reports_permission_required(view):
    @staff_member_required
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.has_perm("reports.view_reports"):
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return wrapped


def _page(request, template, title, **context):
    return render(
        request,
        template,
        {**admin.site.each_context(request), "title": title, **context},
    )


def _csv(filename, header, rows):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response.write("\ufeff")  # byte-order mark, so Excel opens it as UTF-8
    writer = csv.writer(response)
    writer.writerow(header)
    writer.writerows(rows)
    return response


@reports_permission_required
def sales_report(request):
    form = ReportRangeForm(request.GET)
    if not form.is_valid():
        return _page(request, "reports/sales.html", _("Sales"), form=form)
    days = daily_sales(form.period)
    if request.GET.get("format") == "csv":
        return _csv(
            f"sales-{form.period.start}-{form.period.end}.csv",
            ["day", "orders", "revenue", "discounts"],
            ((d.day, d.orders, d.revenue, d.discounts) for d in days),
        )
    best_day = max((day.revenue for day in days), default=0)
    return _page(
        request,
        "reports/sales.html",
        _("Sales"),
        form=form,
        period=form.period,
        summary=summarize(days),
        # Each day with its bar width (a percentage of the best day) for the CSS bar chart.
        rows=list(zip(days, (_percent(day.revenue, best_day) for day in days), strict=True)),
    )


def _percent(value, best) -> int:
    return int(value * 100 / best) if best else 0


@reports_permission_required
def top_products_report(request):
    form = ReportRangeForm(request.GET)
    if not form.is_valid():
        return _page(request, "reports/top_products.html", _("Top products"), form=form)
    products = top_products(form.period)
    if request.GET.get("format") == "csv":
        return _csv(
            f"top-products-{form.period.start}-{form.period.end}.csv",
            ["sku", "name", "units", "orders", "revenue"],
            ((p.sku, p.name, p.units, p.orders, p.revenue) for p in products),
        )
    return _page(
        request, "reports/top_products.html", _("Top products"), form=form, products=products
    )


@reports_permission_required
def low_stock_report(request):
    threshold = settings.SHOP_LOW_STOCK_LEVEL
    items = low_stock(threshold)
    if request.GET.get("format") == "csv":
        return _csv(
            "low-stock.csv",
            ["sku", "name", "on_hand", "reserved", "available"],
            ((i.sku, i.name, i.on_hand, i.reserved, i.available) for i in items),
        )
    return _page(
        request, "reports/low_stock.html", _("Low stock"), items=items, threshold=threshold
    )
