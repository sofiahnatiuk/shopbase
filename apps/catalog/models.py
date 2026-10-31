from django.contrib.postgres.indexes import GinIndex
from django.contrib.postgres.search import SearchVector, SearchVectorField
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.utils.translation import gettext_lazy as _

from .slugs import unique_slug


class Category(models.Model):
    """A node in the category tree. Top-level categories have no parent."""

    name = models.CharField(_("name"), max_length=150)
    slug = models.SlugField(
        _("slug"),
        max_length=170,
        unique=True,
        allow_unicode=True,
        blank=True,
        help_text=_("Leave empty to generate it from the name."),
    )
    # PROTECT: a category with subcategories cannot be deleted by accident.
    parent = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="children",
        verbose_name=_("parent category"),
    )

    class Meta:
        verbose_name = _("category")
        verbose_name_plural = _("categories")
        ordering = ["name"]
        constraints = [
            # The simplest loop. Longer ones (A -> B -> A) are caught in clean().
            models.CheckConstraint(
                condition=~models.Q(parent=models.F("pk")),
                name="catalog_category_not_own_parent",
                violation_error_message=_("A category cannot be its own parent."),
            ),
        ]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_slug(Category, self.name, fallback="category", exclude_pk=self.pk)
        super().save(*args, **kwargs)

    def clean(self):
        super().clean()
        if self.pk and self.parent_id:
            # Imported here because selectors imports this module.
            from .selectors import category_ancestor_ids

            if self.pk in category_ancestor_ids(self.parent_id):
                raise ValidationError(
                    {
                        "parent": _(
                            "A category cannot be placed inside one of its own subcategories."
                        )
                    }
                )


class Product(models.Model):
    """Something the shop sells. Products are deactivated, never deleted: orders refer to them."""

    sku = models.CharField(
        _("SKU"),
        max_length=64,
        unique=True,
        help_text=_("Stock keeping unit, stored in upper case."),
    )
    name = models.CharField(_("name"), max_length=200)
    slug = models.SlugField(
        _("slug"),
        max_length=220,
        unique=True,
        allow_unicode=True,
        blank=True,
        help_text=_("Leave empty to generate it from the name."),
    )
    description = models.TextField(_("description"), blank=True)
    # Money is Decimal, numeric(12,2), in the single shop currency (decision D6).
    price = models.DecimalField(_("price"), max_digits=12, decimal_places=2)
    category = models.ForeignKey(
        Category, on_delete=models.PROTECT, related_name="products", verbose_name=_("category")
    )
    is_active = models.BooleanField(
        _("active"), default=True, help_text=_("Inactive products are hidden from the shop.")
    )
    created_at = models.DateTimeField(_("created"), auto_now_add=True)
    updated_at = models.DateTimeField(_("updated"), auto_now=True)
    # Full-text search document (decision D12), computed by PostgreSQL itself from the
    # columns below whenever a row is written, so application code never maintains it.
    # Matches in the name or SKU (weight A) rank above matches in the description (B).
    # "simple" config: no language-specific stemming, which suits Ukrainian and English text.
    search_vector = models.GeneratedField(
        expression=(
            SearchVector("name", "sku", weight="A", config="simple")
            + SearchVector("description", weight="B", config="simple")
        ),
        output_field=SearchVectorField(),
        db_persist=True,
    )

    class Meta:
        verbose_name = _("product")
        verbose_name_plural = _("products")
        ordering = ["name"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(price__gt=0),
                name="catalog_product_price_positive",
                violation_error_message=_("The price must be greater than zero."),
            ),
        ]
        indexes = [
            GinIndex(fields=["search_vector"], name="catalog_product_search_gin"),
        ]

    def __str__(self):
        return f"{self.sku} {self.name}"

    def save(self, *args, **kwargs):
        # Also here, not only in clean(): code paths such as imports save without full_clean().
        self.sku = self.sku.strip().upper()
        if not self.slug:
            self.slug = unique_slug(Product, self.name, fallback=self.sku, exclude_pk=self.pk)
        super().save(*args, **kwargs)

    def clean(self):
        super().clean()
        # One spelling per SKU, so "ab-1" and "AB-1" cannot become two products.
        self.sku = self.sku.strip().upper()

    @property
    def main_image(self):
        """The main image, else the first one, else None. Uses prefetched images if loaded."""
        images = self.images.all()
        return images[0] if images else None


def product_image_path(instance, filename):
    """Where an image file is stored. ``filename`` is already a random name (see prepare_image)."""
    return f"products/{filename}"


class ProductImage(models.Model):
    """A photo of a product. Files are checked and re-encoded before they are stored."""

    product = models.ForeignKey(
        Product, on_delete=models.CASCADE, related_name="images", verbose_name=_("product")
    )
    image = models.ImageField(
        _("image"),
        upload_to=product_image_path,
        width_field="width",
        height_field="height",
    )
    # Stored so pages can reserve the space before the image loads (no layout jump).
    width = models.PositiveIntegerField(_("width"), editable=False)
    height = models.PositiveIntegerField(_("height"), editable=False)
    alt_text = models.CharField(
        _("alternative text"),
        max_length=200,
        blank=True,
        help_text=_("Describes the picture for screen readers and when it cannot load."),
    )
    position = models.PositiveSmallIntegerField(_("position"), default=0)
    is_primary = models.BooleanField(
        _("main image"), default=False, help_text=_("Shown in product lists.")
    )

    class Meta:
        verbose_name = _("product image")
        verbose_name_plural = _("product images")
        # The main image first, then by position. Product.main_image relies on this.
        ordering = ["-is_primary", "position", "id"]
        constraints = [
            # Partial unique index: at most one main image per product.
            models.UniqueConstraint(
                fields=["product"],
                condition=models.Q(is_primary=True),
                name="catalog_productimage_one_primary",
                violation_error_message=_("This product already has a main image."),
            ),
        ]

    def __str__(self):
        return f"Image {self.pk} of product {self.product_id}"

    def save(self, *args, **kwargs):
        # When the file is replaced, the old one is no longer referenced by any row.
        if self.pk:
            previous = ProductImage.objects.filter(pk=self.pk).values_list("image", flat=True)
            old_name = previous.first()
            if old_name and old_name != self.image.name:
                delete_file_after_commit(self.image.storage, old_name)
        super().save(*args, **kwargs)


def delete_file_after_commit(storage, name):
    """Delete a stored file once the current transaction has committed.

    Deleting straight away would lose the file if the transaction then rolled back,
    leaving a row that points to nothing. Deleting after commit can at worst leave an
    unused file behind (if the process dies in between), which is harmless.
    """
    transaction.on_commit(lambda: storage.delete(name))
