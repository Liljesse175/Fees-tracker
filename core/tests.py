from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import AcademicYear, Term
from fees.models import FeeCategory, Invoice, InvoiceItem
from payments.models import Payment, PaymentAccount, PaymentAllocation
from students.models import Student


class DashboardTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser(
            username='dashboard-admin', email='admin@example.com', password='GoodPassword123!',
        )
        self.client.force_login(self.user)

    def test_outstanding_balance_uses_invoice_allocations(self):
        year = AcademicYear.objects.create(
            name='2026/2027', starts_on=date(2026, 9, 1), ends_on=date(2027, 7, 31),
        )
        term = Term.objects.create(
            academic_year=year, name=Term.Name.FIRST, starts_on=date(2026, 9, 1), ends_on=date(2026, 12, 20),
        )
        student = Student.objects.create(
            student_id='DASH-001', first_name='Kofi', last_name='Mensah', class_or_grade='JHS 1',
        )
        category = FeeCategory.objects.create(name='Tuition')
        invoice = Invoice.objects.create(
            student=student,
            academic_year=year,
            term=term,
            invoice_number='INV-001',
            issue_date=date(2026, 9, 1),
            due_date=date(2026, 10, 1),
        )
        InvoiceItem.objects.create(
            invoice=invoice,
            category=category,
            description='Tuition',
            quantity=1,
            unit_price=Decimal('100.00'),
        )
        invoice.issue()
        account = PaymentAccount.objects.create(name='Cash desk', account_type=PaymentAccount.Type.CASH, currency='GHS')
        payment = Payment.objects.create(
            student=student,
            account=account,
            amount=Decimal('30.00'),
            received_at=timezone.now(),
            status=Payment.Status.CONFIRMED,
            reference='PAY-001',
        )
        PaymentAllocation.objects.create(payment=payment, invoice=invoice, amount=Decimal('20.00'))

        response = self.client.get(reverse('core:dashboard'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['total_invoiced'], Decimal('100.00'))
        self.assertEqual(response.context['total_collected'], Decimal('30.00'))
        self.assertEqual(response.context['outstanding_total'], Decimal('80.00'))

    def test_dashboard_requires_authorized_staff(self):
        self.client.logout()
        response = self.client.get(reverse('core:dashboard'))
        self.assertEqual(response.status_code, 302)

        user = get_user_model().objects.create_user(username='unassigned-staff', is_staff=True)
        self.client.force_login(user)
        response = self.client.get(reverse('core:dashboard'))
        self.assertEqual(response.status_code, 403)

    def test_overlapping_academic_years_are_rejected(self):
        AcademicYear.objects.create(name='2026/2027', starts_on=date(2026, 9, 1), ends_on=date(2027, 7, 31))
        with self.assertRaises(ValidationError):
            AcademicYear.objects.create(
                name='2027/2028', starts_on=date(2027, 6, 1), ends_on=date(2028, 5, 31),
            )

    def test_overlapping_terms_are_rejected(self):
        year = AcademicYear.objects.create(
            name='2026/2027', starts_on=date(2026, 9, 1), ends_on=date(2027, 7, 31),
        )
        Term.objects.create(
            academic_year=year,
            name=Term.Name.FIRST,
            starts_on=date(2026, 9, 1),
            ends_on=date(2026, 12, 20),
        )
        with self.assertRaises(ValidationError):
            Term.objects.create(
                academic_year=year,
                name=Term.Name.SECOND,
                starts_on=date(2026, 12, 1),
                ends_on=date(2027, 3, 31),
            )
