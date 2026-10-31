"""URL slugs for catalog objects."""

from django.utils.text import slugify


def unique_slug(model, text: str, *, fallback: str, exclude_pk=None) -> str:
    """Return a slug for ``text`` that no other row of ``model`` uses yet.

    Product content is single-language and often Ukrainian, so the slug keeps Cyrillic
    letters (``allow_unicode``); the default ``slugify`` would drop them and leave nothing.
    ``fallback`` (for example the SKU) is used when the text gives no usable slug.
    Collisions get a numeric suffix: "chai", "chai-2", "chai-3"...

    Two rows saved at the same moment with the same name could still pick the same slug;
    the unique constraint then rejects one of them instead of storing a duplicate.
    """
    max_length = model._meta.get_field("slug").max_length
    base = slugify(text, allow_unicode=True) or slugify(fallback, allow_unicode=True)
    # Leave room for a suffix such as "-12".
    base = base[: max_length - 5].strip("-")

    others = model.objects.exclude(pk=exclude_pk) if exclude_pk else model.objects.all()
    candidate, number = base, 2
    while others.filter(slug=candidate).exists():
        candidate, number = f"{base}-{number}", number + 1
    return candidate
