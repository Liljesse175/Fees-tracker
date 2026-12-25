PARENT_GROUP_NAME = 'Parent/Guardian'


def has_parent_portal_access(user):
    if not user.is_authenticated or user.is_staff:
        return False
    profile = getattr(user, 'parent_profile', None)
    return bool(
        profile
        and profile.is_approved
        and user.groups.filter(name=PARENT_GROUP_NAME).exists()
    )
