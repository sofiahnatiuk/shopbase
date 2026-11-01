"""Authentication backend: Django's ``ModelBackend`` plus the login throttle."""

from django.contrib.auth.backends import ModelBackend

from .throttle import login_is_locked


class ThrottledModelBackend(ModelBackend):
    """Checks email and password like ``ModelBackend``, but not for an email whose login is
    locked after repeated failures. Used by every login (the shop's and the admin's), so the
    throttle cannot be bypassed through another login page."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        if username and login_is_locked(username):
            return None  # Django then sends user_login_failed, as for a wrong password
        return super().authenticate(request, username=username, password=password, **kwargs)
