from django import forms
from django.contrib.auth.forms import AuthenticationForm, PasswordResetForm
from parents.permissions import has_parent_portal_access


class StaffAuthenticationForm(AuthenticationForm):
    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if not user.is_staff and not has_parent_portal_access(user):
            raise forms.ValidationError(
                'This account is not approved for the staff or parent portal.',
                code='not_authorized',
            )


class StaffPasswordResetForm(PasswordResetForm):
    """Only target active staff or approved parent accounts."""

    def get_users(self, email):
        active_users = super().get_users(email)
        return (
            user for user in active_users
            if user.is_staff or has_parent_portal_access(user)
        )

    email = forms.EmailField(
        label='Account email',
        widget=forms.EmailInput(attrs={'class': 'form-control', 'autocomplete': 'email'}),
    )
