from datetime import timedelta

from django import forms
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from pydantic import ValidationError as PydanticValidationError

from .schemas import ReportRange

DEFAULT_DAYS = 30


class ReportRangeForm(forms.Form):
    """The period of a report. Days are days in the viewer's timezone (TimezoneMiddleware)."""

    start = forms.DateField(label=_("From"), widget=forms.DateInput(attrs={"type": "date"}))
    end = forms.DateField(label=_("To"), widget=forms.DateInput(attrs={"type": "date"}))

    def __init__(self, data=None, **kwargs):
        today = timezone.localdate()  # in the active (viewer's) timezone
        defaults = {"start": today - timedelta(days=DEFAULT_DAYS - 1), "end": today}
        # Without parameters in the URL, show the last 30 days instead of an empty form.
        super().__init__(data if data and "start" in data else defaults, **kwargs)

    def clean(self):
        super().clean()
        cleaned_data = self.cleaned_data
        if not self.errors:
            try:
                self.period = ReportRange(
                    start=cleaned_data["start"],
                    end=cleaned_data["end"],
                    timezone=timezone.get_current_timezone_name(),
                )
            except PydanticValidationError as error:
                message = error.errors()[0]["msg"].removeprefix("Value error, ")
                raise forms.ValidationError(message) from None
        return cleaned_data
