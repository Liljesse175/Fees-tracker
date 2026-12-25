from django.contrib.auth import views as auth_views
from django.urls import reverse
from django.urls import path, reverse_lazy

from .forms import StaffAuthenticationForm, StaffPasswordResetForm
from parents.permissions import has_parent_portal_access


class RoleAwareLoginView(auth_views.LoginView):
    def get_success_url(self):
        user = self.request.user
        if has_parent_portal_access(user):
            return reverse('parents:dashboard')
        return super().get_success_url()

app_name = 'accounts'

urlpatterns = [
    path('login/', RoleAwareLoginView.as_view(
        authentication_form=StaffAuthenticationForm,
        template_name='registration/login.html',
        redirect_authenticated_user=True,
    ), name='login'),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),
    path('password-change/', auth_views.PasswordChangeView.as_view(
        template_name='registration/password_change_form.html',
        success_url=reverse_lazy('accounts:password_change_done'),
    ), name='password_change'),
    path('password-change/done/', auth_views.PasswordChangeDoneView.as_view(
        template_name='registration/password_change_done.html',
    ), name='password_change_done'),
    path('password-reset/', auth_views.PasswordResetView.as_view(
        form_class=StaffPasswordResetForm,
        template_name='registration/password_reset_form.html',
        email_template_name='registration/password_reset_email.html',
        success_url=reverse_lazy('accounts:password_reset_done'),
    ), name='password_reset'),
    path('password-reset/done/', auth_views.PasswordResetDoneView.as_view(
        template_name='registration/password_reset_done.html',
    ), name='password_reset_done'),
    path('reset/<uidb64>/<token>/', auth_views.PasswordResetConfirmView.as_view(
        template_name='registration/password_reset_confirm.html',
        success_url=reverse_lazy('accounts:password_reset_complete'),
    ), name='password_reset_confirm'),
    path('reset/done/', auth_views.PasswordResetCompleteView.as_view(
        template_name='registration/password_reset_complete.html',
    ), name='password_reset_complete'),
]
