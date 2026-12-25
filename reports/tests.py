from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse


class FinancialReportAccessTests(TestCase):
    def test_parent_account_cannot_view_staff_reports(self):
        parent = get_user_model().objects.create_user(
            username='report-parent', password='GoodPassword123!',
        )
        self.client.force_login(parent)

        response = self.client.get(reverse('reports:financial_report'))

        self.assertEqual(response.status_code, 403)

    def test_staff_needs_both_invoice_and_payment_view_permissions(self):
        staff = get_user_model().objects.create_user(
            username='report-staff', password='GoodPassword123!', is_staff=True,
        )
        staff.user_permissions.add(
            Permission.objects.get(codename='view_invoice', content_type__app_label='fees'),
        )
        self.client.force_login(staff)

        response = self.client.get(reverse('reports:financial_report'))

        self.assertEqual(response.status_code, 403)

    def test_staff_with_financial_view_permissions_can_view_reports(self):
        staff = get_user_model().objects.create_user(
            username='report-accountant', password='GoodPassword123!', is_staff=True,
        )
        staff.user_permissions.add(
            Permission.objects.get(codename='view_invoice', content_type__app_label='fees'),
            Permission.objects.get(codename='view_payment', content_type__app_label='payments'),
        )
        self.client.force_login(staff)

        response = self.client.get(reverse('reports:financial_report'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Financial reports')
