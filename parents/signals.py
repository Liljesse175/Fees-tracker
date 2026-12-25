from django.contrib.auth.models import Group
from django.db.models.signals import post_save
from django.dispatch import receiver

from .models import ParentProfile
from .permissions import PARENT_GROUP_NAME


@receiver(post_save, sender=ParentProfile)
def add_parent_group_to_profile_user(sender, instance, **kwargs):
    if instance.user.is_staff:
        return
    group = Group.objects.filter(name=PARENT_GROUP_NAME).first()
    if group:
        instance.user.groups.add(group)
