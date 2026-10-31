"""Thin views: parse the request, call a service, choose the response."""

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth import views as auth_views
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import redirect
from django.urls import reverse_lazy
from django.utils.translation import gettext_lazy as _
from django.views.generic import FormView, TemplateView

from .exceptions import EmailAlreadyRegisteredError
from .forms import EmailAuthenticationForm, ProfileForm, RegistrationForm
from .services import ensure_profile, register_user, update_profile
from .session import remember_timezone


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
            user = register_user(form.to_command())
        except EmailAlreadyRegisteredError:
            # Trade-off: telling the visitor the address is taken reveals that it has an
            # account (user enumeration). A shop needs this feedback to be usable; the
            # common mitigations (rate limiting, email confirmation) are not built yet.
            form.add_error("email", _("An account with this email address already exists."))
            return self.form_invalid(form)

        login(self.request, user)
        messages.success(self.request, _("Welcome! Your account has been created."))
        return super().form_valid(form)


class LoginView(auth_views.LoginView):
    template_name = "accounts/login.html"
    authentication_form = EmailAuthenticationForm
    redirect_authenticated_user = True


class AccountView(LoginRequiredMixin, TemplateView):
    """The customer's account page. Addresses are added to it next."""

    template_name = "accounts/account.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["profile"] = ensure_profile(self.request.user)
        return context


class ProfileUpdateView(LoginRequiredMixin, FormView):
    template_name = "accounts/profile.html"
    form_class = ProfileForm
    success_url = reverse_lazy("accounts:account")

    def get_initial(self):
        return ProfileForm.initial_from(ensure_profile(self.request.user))

    def form_valid(self, form):
        profile = update_profile(self.request.user, form.to_command())
        # Takes effect from the next request, which is the redirect below.
        remember_timezone(self.request, profile)
        messages.success(self.request, _("Your profile has been saved."))
        return super().form_valid(form)
