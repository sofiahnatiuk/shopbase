"""Root URL configuration."""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView

urlpatterns = [
    path("admin/", admin.site.urls),
    path("staff/reports/", include("apps.reports.urls")),
    path("accounts/", include("apps.accounts.urls")),
    path("products/", include("apps.catalog.urls")),
    path("cart/", include("apps.cart.urls")),
    # /checkout/ and /orders/...
    path("", include("apps.orders.urls")),
    path("", include("apps.common.urls")),
    # No separate landing page yet: the product list is the home page.
    path("", RedirectView.as_view(pattern_name="catalog:product_list"), name="home"),
]

# Uploaded media in development only. In production a web server or CDN in front of the
# app serves the media volume; Django should not stream user files in production.
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
