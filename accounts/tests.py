from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core import mail
from django.test import TestCase
from django.test.utils import override_settings
from django.urls import reverse


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class StaffAuthenticationTests(TestCase):
    def setUp(self):
        mail.outbox.clear()

    def test_login_page_is_available(self):
        response = self.client.get(reverse('accounts:login'))
        self.assertEqual(response.status_code, 200)

    def test_non_staff_cannot_sign_in(self):
        user_model = get_user_model()
        user_model.objects.create_user(username='student', password='GoodPassword123!')
        response = self.client.post(reverse('accounts:login'), {
            'username': 'student',
            'password': 'GoodPassword123!',
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context['user'].is_authenticated)
        self.assertContains(response, 'not approved')

    def test_approved_parent_can_sign_in_and_unapproved_parent_cannot(self):
        from parents.models import ParentProfile

        user = get_user_model().objects.create_user(
            username='parent', password='GoodPassword123!', first_name='Mansa',
        )
        ParentProfile.objects.create(user=user, is_approved=False)
        response = self.client.post(reverse('accounts:login'), {
            'username': 'parent', 'password': 'GoodPassword123!',
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context['user'].is_authenticated)

        ParentProfile.objects.filter(user=user).update(is_approved=True)
        response = self.client.post(reverse('accounts:login'), {
            'username': 'parent', 'password': 'GoodPassword123!',
        })
        self.assertRedirects(response, reverse('parents:dashboard'), fetch_redirect_response=False)

    def test_assigning_parent_group_creates_unapproved_profile(self):
        from parents.models import ParentProfile

        user = get_user_model().objects.create_user(
            username='new-parent', password='GoodPassword123!',
        )
        user.groups.add(Group.objects.get(name='Parent/Guardian'))
        profile = ParentProfile.objects.get(user=user)
        self.assertFalse(profile.is_approved)

    def test_default_staff_roles_have_limited_financial_permissions(self):
        officer = Group.objects.get(name='Accounts Officer')
        administrator = Group.objects.get(name='Administrator')
        parent_group = Group.objects.get(name='Parent/Guardian')
        self.assertFalse(parent_group.permissions.exists())
        self.assertTrue(officer.permissions.filter(
            content_type__app_label='students', codename='view_student',
        ).exists())
        self.assertTrue(officer.permissions.filter(
            content_type__app_label='payments', codename='add_payment',
        ).exists())
        self.assertFalse(officer.permissions.filter(
            content_type__app_label='payments', codename='delete_payment',
        ).exists())
        self.assertFalse(officer.permissions.filter(
            content_type__app_label='fees', codename='apply_invoice_discount',
        ).exists())
        self.assertFalse(officer.permissions.filter(
            content_type__app_label='fees', codename='cancel_invoice',
        ).exists())
        self.assertTrue(administrator.permissions.filter(
            content_type__app_label='fees', codename='apply_invoice_discount',
        ).exists())
        self.assertTrue(administrator.permissions.filter(
            content_type__app_label='fees', codename='cancel_invoice',
        ).exists())

    def test_password_reset_only_targets_staff_users(self):
        user_model = get_user_model()
        user_model.objects.create_user(username='staff', email='staff@example.com', password='GoodPassword123!', is_staff=True)
        user_model.objects.create_user(username='public', email='public@example.com', password='GoodPassword123!')

        response = self.client.post(reverse('accounts:password_reset'), {'email': 'staff@example.com'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(mail.outbox), 1)

        response = self.client.post(reverse('accounts:password_reset'), {'email': 'public@example.com'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(mail.outbox), 1)
