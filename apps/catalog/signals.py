"""Keep stored files in step with ProductImage rows."""

from django.db.models.signals import post_delete
from django.dispatch import receiver

from .models import ProductImage, delete_file_after_commit


@receiver(post_delete, sender=ProductImage)
def delete_image_file(sender, instance, **kwargs):
    # A signal rather than ProductImage.delete(): it also runs when rows are removed by a
    # queryset delete or by a cascade, where model delete() methods are not called.
    if instance.image:
        delete_file_after_commit(instance.image.storage, instance.image.name)
