from datetime import date, timedelta
from decimal import Decimal
import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from core.models import AcademicYear, Term
from fees.models import FeeCategory, Invoice, InvoiceItem
from students.models import Student


from .gateways.hubtel import HubtelError
from .models import Payment, PaymentAccount, PaymentAllocation, PaymentReversal, reverse_payment
from .services import (
    confirm_hubtel_payment,
    create_hubtel_payment,
    fail_hubtel_payment,
    get_hubtel_checkout_url,
    record_manual_payment,
)


class ManualPaymentTests(TestCase):
    def setUp(self):
        today = timezone.localdate()
        self.year = AcademicYear.objects.create(
            name='2026/2027', starts_on=date(2026, 9, 1), ends_on=date(2027, 7, 31),
        )
        self.term = Term.objects.create(
            academic_year=self.year,
            name=Term.Name.SECOND,
            starts_on=date(2026, 12, 21),
            ends_on=date(2027, 4, 10),
        )
        self.category = FeeCategory.objects.create(name='Payment test tuition')
        self.student = Student.objects.create(
            student_id='PAY-001', first_name='Ama', last_name='Mensah', class_or_grade='JHS 1',
        )
        self.other_student = Student.objects.create(
            student_id='PAY-002', first_name='Yaw', last_name='Owusu', class_or_grade='JHS 1',
        )
        self.account = PaymentAccount.objects.create(
            name='Payment test cash desk', account_type=PaymentAccount.Type.CASH,
        )
        self.user = get_user_model().objects.create_user(username='cashier', password='safe-test-password')
        self.invoice_one = self.make_invoice('PAY-INV-001', self.student, today)
        self.invoice_two = self.make_invoice('PAY-INV-002', self.student, today)
        self.other_invoice = self.make_invoice('PAY-INV-003', self.other_student, today)

    def make_invoice(self, number, student, today):
        invoice = Invoice.objects.create(
            student=student,
            academic_year=self.year,
            term=self.term,
            invoice_number=number,
            issue_date=today,
            due_date=today + timedelta(days=30),
        )
        InvoiceItem.objects.create(
            invoice=invoice,
            category=self.category,
            description='Tuition',
            quantity=1,
            unit_price=Decimal('100.00'),
        )
        invoice.issue()
        return invoice

    def payment_data(self, amount='100.00'):
        return {
            'student': self.student,
            'account': self.account,
            'method': Payment.Method.CASH,
            'amount': Decimal(amount),
            'received_at': timezone.now(),
            'reference': '',
            'notes': '',
        }

    def test_manual_payment_can_be_split_between_student_invoices(self):
        payment = record_manual_payment(
            cleaned_data=self.payment_data('75.00'),
            allocations=[
                {'invoice': self.invoice_one, 'amount': Decimal('25.00')},
                {'invoice': self.invoice_two, 'amount': Decimal('50.00')},
            ],
            user=self.user,
        )
        self.invoice_one.refresh_from_db()
        self.invoice_two.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.CONFIRMED)
        self.assertEqual(payment.allocated_amount, Decimal('75.00'))
        self.assertEqual(self.invoice_one.amount_paid, Decimal('25.00'))
        self.assertEqual(self.invoice_two.amount_paid, Decimal('50.00'))
        self.assertEqual(payment.recorded_by, self.user)

    def test_payment_allocation_cannot_exceed_received_amount(self):
        with self.assertRaises(ValidationError):
            record_manual_payment(
                cleaned_data=self.payment_data('40.00'),
                allocations=[{'invoice': self.invoice_one, 'amount': Decimal('41.00')}],
                user=self.user,
            )
        self.assertFalse(Payment.objects.exists())

    def test_payment_cannot_be_allocated_to_another_student_or_overdue_invoice_balance(self):
        with self.assertRaises(ValidationError):
            record_manual_payment(
                cleaned_data=self.payment_data('20.00'),
                allocations=[{'invoice': self.other_invoice, 'amount': Decimal('20.00')}],
                user=self.user,
            )

    def test_reversal_is_audited_and_restores_invoice_balance(self):
        payment = record_manual_payment(
            cleaned_data=self.payment_data('30.00'),
            allocations=[{'invoice': self.invoice_one, 'amount': Decimal('30.00')}],
            user=self.user,
        )
        reverse_payment(payment.pk, self.user, 'Duplicate cash receipt entry')
        payment.refresh_from_db()
        self.invoice_one.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.REVERSED)
        self.assertEqual(self.invoice_one.amount_paid, Decimal('0.00'))
        self.assertEqual(self.invoice_one.balance_due, Decimal('100.00'))
        self.assertEqual(PaymentReversal.objects.get(payment=payment).reason, 'Duplicate cash receipt entry')
        with self.assertRaises(ValidationError):
            payment.delete()

    def test_payment_entry_is_available_only_to_authorized_staff(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse('payments:create'))
        self.assertEqual(response.status_code, 403)

        admin = get_user_model().objects.create_superuser(
            username='payment-admin', email='payment-admin@example.com', password='safe-test-password',
        )
        self.client.force_login(admin)
        response = self.client.get(reverse('payments:create'))
        self.assertEqual(response.status_code, 200)

    @override_settings(HUBTEL_API_ID='', HUBTEL_API_KEY='', HUBTEL_COLLECTION_ACCOUNT='')
    def test_hubtel_checkout_is_staff_only_and_requires_configuration(self):
        response = self.client.get(reverse('payments:hubtel_start'))
        self.assertEqual(response.status_code, 302)
        admin = get_user_model().objects.create_superuser(
            username='gateway-admin', email='gateway-admin@example.com', password='safe-test-password',
        )
        self.client.force_login(admin)
        response = self.client.get(reverse('payments:hubtel_start'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Hubtel is not configured')

    def test_hubtel_payment_reserves_invoice_until_verified(self):
        account = PaymentAccount.objects.create(
            name='Payment test Hubtel', account_type=PaymentAccount.Type.HUBTEL,
        )
        payment = create_hubtel_payment(
            student=self.student, invoice_id=self.invoice_one.pk, account=account, user=self.user,
        )
        self.invoice_one.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.PENDING)
        self.assertEqual(self.invoice_one.balance_available, Decimal('0.00'))
        confirmed = confirm_hubtel_payment(payment.pk, {
            'status': 'Paid', 'clientReference': payment.reference,
            'amount': '100.00', 'transactionId': 'HBTX12345',
            'paymentType': 'Mobile Money',
        })
        self.invoice_one.refresh_from_db()
        self.assertEqual(confirmed.status, Payment.Status.CONFIRMED)
        self.assertEqual(confirmed.gateway_transaction_id, 'HBTX12345')
        self.assertEqual(self.invoice_one.amount_paid, Decimal('100.00'))

    def test_hubtel_wrong_amount_does_not_confirm(self):
        account = PaymentAccount.objects.create(
            name='Payment test Hubtel amount', account_type=PaymentAccount.Type.HUBTEL,
        )
        payment = create_hubtel_payment(
            student=self.student, invoice_id=self.invoice_one.pk, account=account, user=self.user,
        )
        with self.assertRaises(ValidationError):
            confirm_hubtel_payment(payment.pk, {
                'status': 'Paid', 'clientReference': payment.reference,
                'amount': '99.99', 'transactionId': 'HBTX12346',
            })
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.PENDING)

    def test_failed_hubtel_checkout_releases_invoice_reservation(self):
        account = PaymentAccount.objects.create(
            name='Payment test Hubtel failure', account_type=PaymentAccount.Type.HUBTEL,
        )
        payment = create_hubtel_payment(
            student=self.student, invoice_id=self.invoice_one.pk, account=account, user=self.user,
        )
        fail_hubtel_payment(payment.pk, 'Checkout abandoned')
        self.invoice_one.refresh_from_db()
        self.assertEqual(self.invoice_one.balance_available, Decimal('100.00'))

    @patch('payments.services.initialize_checkout', side_effect=HubtelError('Hubtel rejected the request (HTTP 403).'))
    def test_checkout_initialization_error_fails_payment_and_releases_invoice(self, initialize_checkout):
        account = PaymentAccount.objects.create(
            name='Payment test Hubtel init error', account_type=PaymentAccount.Type.HUBTEL,
        )
        payment = create_hubtel_payment(
            student=self.student, invoice_id=self.invoice_one.pk, account=account, user=self.user,
        )

        with self.assertRaises(HubtelError):
            get_hubtel_checkout_url(
                payment=payment, email='', callback_url='https://example.test/callback',
                return_url='https://example.test/return', cancellation_url='https://example.test/cancel',
            )

        payment.refresh_from_db()
        self.invoice_one.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.FAILED)
        self.assertIn('HTTP 403', payment.gateway_error)
        self.assertEqual(self.invoice_one.balance_available, Decimal('100.00'))

    @patch('payments.views.get_transaction_status', return_value={'status': 'Unpaid'})
    def test_hubtel_callback_cannot_confirm_using_untrusted_paid_payload(self, get_status):
        account = PaymentAccount.objects.create(
            name='Payment test Hubtel callback', account_type=PaymentAccount.Type.HUBTEL,
        )
        payment = create_hubtel_payment(
            student=self.student, invoice_id=self.invoice_one.pk, account=account, user=self.user,
        )
        payload = {
            'ResponseCode': '0000', 'Status': 'Paid',
            'Data': {'ClientReference': payment.reference, 'Amount': '100.00'},
        }

        response = self.client.post(
            reverse('payments:hubtel_callback'),
            data=json.dumps(payload), content_type='application/json',
        )

        payment.refresh_from_db()
        self.assertEqual(response.status_code, 503)
        self.assertEqual(payment.status, Payment.Status.PENDING)
        get_status.assert_called_once_with(payment.reference)
