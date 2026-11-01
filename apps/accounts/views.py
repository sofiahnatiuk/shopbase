"""Thin views: parse the request, call a service, choose the response."""

from typing import Any, cast

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth import views as auth_views
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpRequest, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse_lazy
from django.utils import translation
from django.utils.decorators import method_decorator
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext_lazy as _
from django.views.decorators.debug import sensitive_post_parameters
from django.views.generic import FormView, TemplateView, View

from .exceptions import EmailAlreadyRegisteredError
from .forms import (
    AddressForm,
    EmailAuthenticationForm,
    LanguageForm,
    ProfileForm,
    RegistrationForm,
)
from .models import Address, User
from .services import (
    add_address,
    change_language,
    delete_address,
    ensure_profile,
    register_user,
    set_default_address,
    update_address,
    update_profile,
)
from .session import remember_language, remember_timezone, use_language

# Keeps these POST values out of error reports (the debug page, mails to admins). Django's
# LoginView already hides all of its POST data.
hide_passwords = method_decorator(sensitive_post_parameters("password1", "password2"), "dispatch")
hide_phone = method_decorator(sensitive_post_parameters("phone"), "dispatch")
hide_street = method_decorator(sensitive_post_parameters("line1", "line2"), "dispatch")


@hide_passwords
class RegisterView(FormView):
    template_name = "accounts/register.html"
    form_class = RegistrationForm
    success_url = reverse_lazy("accounts:account")

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            return redirect(self.success_url)
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        try:
            user = register_user(form.to_command(language=translation.get_language()))
        except EmailAlreadyRegisteredError:
            # Trade-off: telling the visitor the address is taken reveals that it has an
            # account (user enumeration). A shop needs this feedback to be usable; the
            # common mitigations (rate limiting, email confirmation) are not built yet.
            form.add_error("email", _("An account with this email address already exists."))
            return self.form_invalid(form)

        login(self.request, user)
        messages.success(self.request, _("Welcome! Your account has been created."))
        return remember_language(super().form_valid(form), translation.get_language())


class LoginView(auth_views.LoginView):
    template_name = "accounts/login.html"
    authentication_form = EmailAuthenticationForm
    redirect_authenticated_user = True

    def form_valid(self, form):
        # From now on, pages are shown in the customer's preferred language (the admin
        # login does not do this; staff keep their browser's language there).
        response = super().form_valid(form)
        return remember_language(response, ensure_profile(form.get_user()).language)


class PasswordChangeView(auth_views.PasswordChangeView):
    """Change the password, with the old one as proof. Django keeps this session logged in
    and ends every other session of the account (they carry the old password's hash)."""

    template_name = "accounts/password_change.html"
    success_url = reverse_lazy("accounts:account")

    def form_valid(self, form):
        messages.success(self.request, _("Your password has been changed."))
        return super().form_valid(form)


class AuthenticatedHttpRequest(HttpRequest):
    """For type checkers: behind ``LoginRequiredMixin`` the user is a real ``User``, never
    ``AnonymousUser``. Nothing at runtime uses this class."""

    user: User


class AccountView(LoginRequiredMixin, TemplateView):
    """The customer's account page: details, profile and address book."""

    request: AuthenticatedHttpRequest

    template_name = "accounts/account.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["profile"] = ensure_profile(self.request.user)
        # One query for the whole list; ordering (default first) comes from Address.Meta.
        context["addresses"] = Address.objects.filter(user=self.request.user)
        return context


@hide_phone
class ProfileUpdateView(LoginRequiredMixin, FormView):
    request: AuthenticatedHttpRequest
    template_name = "accounts/profile.html"
    form_class = ProfileForm
    success_url = reverse_lazy("accounts:account")

    def get_initial(self):
        return ProfileForm.initial_from(ensure_profile(self.request.user))

    def form_valid(self, form):
        profile = update_profile(self.request.user, form.to_command())
        # Takes effect from the next request, which is the redirect below.
        remember_timezone(self.request, profile)
        # Already in the new language, so the message below is too.
        use_language(self.request, profile.language)
        messages.success(self.request, _("Your profile has been saved."))
        return remember_language(super().form_valid(form), profile.language)


class OwnAddressMixin(LoginRequiredMixin):
    """Loads the address from the URL, but only from the logged-in customer's own book.

    Filtering by owner in the same query means another customer's address id gives
    404, exactly like an id that does not exist, so ids reveal nothing.
    """

    # Set by View.setup() in the view this is mixed into.
    request: HttpRequest
    kwargs: dict[str, Any]

    def get_address(self) -> Address:
        user = cast(User, self.request.user)  # never anonymous behind LoginRequiredMixin
        return get_object_or_404(Address, pk=self.kwargs["pk"], user=user)


@hide_street
class AddressCreateView(LoginRequiredMixin, FormView):
    request: AuthenticatedHttpRequest
    template_name = "accounts/address_form.html"
    form_class = AddressForm
    success_url = reverse_lazy("accounts:account")

    def form_valid(self, form):
        add_address(self.request.user, form.to_command())
        messages.success(self.request, _("The address has been added."))
        return super().form_valid(form)


@hide_street
class AddressUpdateView(OwnAddressMixin, FormView):
    template_name = "accounts/address_form.html"
    form_class = AddressForm
    success_url = reverse_lazy("accounts:account")
    extra_context = {"editing": True}

    def get_form_kwargs(self):
        self.address = self.get_address()
        return {**super().get_form_kwargs(), "address": self.address}

    def form_valid(self, form):
        update_address(self.address, form.to_command())
        messages.success(self.request, _("The address has been saved."))
        return super().form_valid(form)


class AddressDeleteView(OwnAddressMixin, TemplateView):
    """GET asks for confirmation; POST deletes."""

    template_name = "accounts/address_confirm_delete.html"

    def get_context_data(self, **kwargs):
        return {**super().get_context_data(**kwargs), "address": self.get_address()}

    def post(self, request, *args, **kwargs):
        delete_address(self.get_address())
        messages.success(request, _("The address has been deleted."))
        return redirect("accounts:account")


class AddressSetDefaultView(OwnAddressMixin, View):
    # POST only: it changes data, so it must not be triggerable by a link or prefetch.
    http_method_names = ["post"]

    def post(self, request, *args, **kwargs):
        set_default_address(self.get_address())
        messages.success(request, _("Your default address has been changed."))
        return redirect("accounts:account")


class SetLanguageView(View):
    """The language switcher. Unlike Django's ``set_language`` it also saves the choice in
    the customer's profile, otherwise the next login would switch back."""

    http_method_names = ["post"]

    def post(self, request, *args, **kwargs):
        form = LanguageForm(request.POST)
        if not form.is_valid():
            return HttpResponseBadRequest()
        language = form.cleaned_data["language"]
        # Only back to a page of this site: "next" comes from the browser.
        target = form.cleaned_data["next"]
        if not url_has_allowed_host_and_scheme(
            target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
        ):
            target = "/"
        if request.user.is_authenticated:
            change_language(request.user, language)
        return remember_language(redirect(target), language)
