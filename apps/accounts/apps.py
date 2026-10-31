from django.apps import AppConfig


class AccountsConfig(AppConfig):
    name = "apps.accounts"

    def ready(self):
        # Connects the signal receivers in signals.py.
        from . import signals  # noqa: F401
