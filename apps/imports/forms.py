from django import forms
from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from .exceptions import ImportFileError
from .models import ImportJob
from .services import format_for


class ImportUploadForm(forms.ModelForm):
    class Meta:
        model = ImportJob
        fields = ("file", "dry_run")
        help_texts = {
            "file": _(
                "A .csv or .jsonl file, at most 5 MB. Columns: sku (required), name, description, "
                "price, category (slug), is_active, on_hand. Empty cells leave a product unchanged."
            ),
        }

    def clean_file(self):
        upload = self.cleaned_data["file"]
        if upload.size > settings.IMPORT_MAX_UPLOAD_BYTES:
            raise ValidationError(
                _("The file is larger than %(limit)d MB. Use the import_products command."),
                params={"limit": settings.IMPORT_MAX_UPLOAD_BYTES // (1024 * 1024)},
            )
        try:
            self.file_format = format_for(upload.name)
        except ImportFileError as error:
            raise ValidationError(str(error)) from None
        return upload
