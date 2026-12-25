from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.db.models import Q
from django.db.models.signals import m2m_changed, post_migrate
from django.dispatch import receiver

from parents.permissions import PARENT_GROUP_NAME


def _ensure_parent_profile(user):
    if user and not user.is_staff:
        from parents.models import ParentProfile

        ParentProfile.objects.get_or_create(user=user)


@receiver(m2m_changed, sender=get_user_model().groups.through)
def create_profile_when_parent_group_assigned(sender, instance, action, reverse, pk_set, **kwargs):
    if action != 'post_add' or not pk_set:
        return
    if reverse:
        if instance.name == PARENT_GROUP_NAME:
            for user in get_user_model().objects.filter(pk__in=pk_set, is_staff=False):
                _ensure_parent_profile(user)
        return
    if Group.objects.filter(pk__in=pk_set, name=PARENT_GROUP_NAME).exists():
        _ensure_parent_profile(instance)


@receiver(post_migrate)
def create_default_role_groups(sender, **kwargs):
    if sender.label != 'reports':
        return

    project_apps = ('accounts', 'core', 'students', 'parents', 'fees', 'payments', 'reports')
    all_project_permissions = Permission.objects.filter(content_type__app_label__in=project_apps)

    officer_permissions = all_project_permissions.filter(
        content_type__app_label__in=('core', 'students', 'fees', 'payments'),
    ).filter(
        Q(codename__startswith='view_') | Q(codename__startswith='add_') | Q(codename__startswith='change_'),
    )
    administrator_permissions = all_project_permissions.filter(
        Q(codename__startswith='view_') | Q(codename__startswith='add_') | Q(codename__startswith='change_'),
    ) | Permission.objects.filter(
        content_type__app_label='fees',
        codename__in=('apply_invoice_discount', 'cancel_invoice'),
    ) | Permission.objects.filter(
        content_type__app_label='payments',
        codename='reverse_payment',
    )
    role_permissions = {
        'Super Admin': Permission.objects.all(),
        'Administrator': administrator_permissions,
        'Accounts Officer': officer_permissions,
        # Parents access their linked records through scoped portal views, not staff permissions.
        'Parent/Guardian': None,
    }

    for name, permissions in role_permissions.items():
        group, _ = Group.objects.get_or_create(name=name)
        if permissions is not None:
            group.permissions.add(*permissions)

    parent_group = Group.objects.get(name='Parent/Guardian')
    for user in parent_group.user_set.filter(is_staff=False).iterator():
        _ensure_parent_profile(user)
