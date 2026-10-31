from django.apps import AppConfig


class CatalogConfig(AppConfig):
    name = "apps.catalog"

    def ready(self):
        # Connects the signal receivers in signals.py.
        from . import signals  # noqa: F401
