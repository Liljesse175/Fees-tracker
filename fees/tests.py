from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import AcademicYear, Term
from payments.models import Payment, PaymentAccount, PaymentAllocation
from students.models import Student

from .forms import InvoiceItemForm
from .models import FeeCategory, FeeStructure, Invoice, InvoiceItem
from .services import generate_class_invoices


class FeeStructureTests(TestCase):
    def setUp(self):
        self.year = AcademicYear.objects.create(
            name='2026/2027', starts_on=date(2026, 9, 1), ends_on=date(2027, 7, 31),
        )
        self.term = Term.objects.create(
            academic_year=self.year,
            name=Term.Name.FIRST,
            starts_on=date(2026, 9, 1),
            ends_on=date(2026, 12, 20),
        )
        self.category = FeeCategory.objects.create(name='Tuition')

    def test_fee_structure_saves_ghs_amount_and_mandatory_default(self):
        structure = FeeStructure.objects.create(
            category=self.category,
            academic_year=self.year,
            term=self.term,
            class_or_grade='JHS 1',
            amount=Decimal('1250.00'),
        )
        self.assertEqual(structure.amount, Decimal('1250.00'))
        self.assertTrue(structure.is_mandatory)
        self.assertTrue(structure.is_active)
        self.assertIsNotNone(structure.created_at)

    def test_fee_structure_rejects_non_positive_amount(self):
        with self.assertRaises(ValidationError):
            FeeStructure.objects.create(
                category=self.category,
                academic_year=self.year,
                term=self.term,
                class_or_grade='JHS 1',
                amount=Decimal('0.00'),
            )

    def test_fee_structure_term_must_belong_to_academic_year(self):
        other_year = AcademicYear.objects.create(
            name='2027/2028', starts_on=date(2027, 9, 1), ends_on=date(2028, 7, 31),
        )
        with self.assertRaises(ValidationError):
            FeeStructure.objects.create(
                category=self.category,
                academic_year=other_year,
                term=self.term,
                class_or_grade='JHS 1',
                amount=Decimal('1250.00'),
            )

    def test_duplicate_class_category_term_is_rejected(self):
        FeeStructure.objects.create(
            category=self.category,
            academic_year=self.year,
            term=self.term,
            class_or_grade='JHS 1',
            amount=Decimal('1250.00'),
        )
        with self.assertRaises(ValidationError):
            FeeStructure.objects.create(
                category=self.category,
                academic_year=self.year,
                term=self.term,
                class_or_grade='JHS 1',
                amount=Decimal('1300.00'),
            )


class InvoiceTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.year = AcademicYear.objects.create(
            name='2026/2027', starts_on=date(2026, 9, 1), ends_on=date(2027, 7, 31),
        )
        self.term = Term.objects.create(
            academic_year=self.year,
            name=Term.Name.SECOND,
            starts_on=date(2026, 12, 21),
            ends_on=date(2027, 4, 10),
        )
        self.category = FeeCategory.objects.create(name='Tuition')
        self.student = Student.objects.create(
            student_id='INV-001',
            first_name='Akosua',
            last_name='Amoah',
            class_or_grade='JHS 1',
        )

    def make_invoice(self, due_date=None):
        due_date = due_date or self.today + timedelta(days=14)
        invoice = Invoice.objects.create(
            student=self.student,
            academic_year=self.year,
            term=self.term,
            issue_date=min(self.today, due_date),
            due_date=due_date,
        )
        InvoiceItem.objects.create(
            invoice=invoice,
            category=self.category,
            description='Tuition',
            quantity=1,
            unit_price=Decimal('100.00'),
        )
        return invoice

    def test_invoice_total_is_calculated_from_items(self):
        invoice = self.make_invoice()
        InvoiceItem.objects.create(
            invoice=invoice,
            kind=InvoiceItem.Kind.CHARGE,
            category=self.category,
            description='Books',
            quantity=2,
            unit_price=Decimal('25.00'),
        )
        InvoiceItem.objects.create(
            invoice=invoice,
            kind=InvoiceItem.Kind.DISCOUNT,
            category=None,
            description='Authorized bursary',
            quantity=1,
            unit_price=Decimal('10.00'),
        )

        self.assertEqual(invoice.total_amount, Decimal('140.00'))
        self.assertEqual(invoice.items.get(kind=InvoiceItem.Kind.DISCOUNT).line_total, Decimal('-10.00'))

    def test_payment_status_is_derived_from_confirmed_allocations(self):
        invoice = self.make_invoice()
        invoice.issue()
        self.assertEqual(invoice.payment_status, Invoice.PaymentStatus.UNPAID)

        account = PaymentAccount.objects.create(name='Invoice cash desk', account_type=PaymentAccount.Type.CASH)
        first_payment = Payment.objects.create(
            student=self.student,
            account=account,
            amount=Decimal('30.00'),
            received_at=timezone.now(),
            status=Payment.Status.CONFIRMED,
            reference='INV-PAY-001',
        )
        PaymentAllocation.objects.create(payment=first_payment, invoice=invoice, amount=Decimal('30.00'))
        self.assertEqual(invoice.payment_status, Invoice.PaymentStatus.PARTIALLY_PAID)

        second_payment = Payment.objects.create(
            student=self.student,
            account=account,
            amount=Decimal('70.00'),
            received_at=timezone.now(),
            status=Payment.Status.CONFIRMED,
            reference='INV-PAY-002',
        )
        PaymentAllocation.objects.create(payment=second_payment, invoice=invoice, amount=Decimal('70.00'))
        self.assertEqual(invoice.payment_status, Invoice.PaymentStatus.PAID)
        self.assertEqual(invoice.balance_due, Decimal('0.00'))

    def test_overdue_status_uses_due_date_and_outstanding_balance(self):
        invoice = self.make_invoice(due_date=self.today - timedelta(days=1))
        invoice.issue()
        self.assertEqual(invoice.payment_status, Invoice.PaymentStatus.OVERDUE)

    def test_issued_invoice_is_locked_and_cancellation_preserves_record(self):
        invoice = self.make_invoice()
        invoice.issue()
        invoice.notes = 'Edited after issue'
        with self.assertRaises(ValidationError):
            invoice.save()

        invoice.refresh_from_db()
        invoice.cancel()
        self.assertEqual(invoice.status, Invoice.Status.CANCELLED)
        self.assertEqual(invoice.balance_due, Decimal('0.00'))
        self.assertTrue(Invoice.objects.filter(pk=invoice.pk).exists())

    def test_invoice_with_confirmed_allocation_cannot_be_cancelled(self):
        invoice = self.make_invoice()
        invoice.issue()
        account = PaymentAccount.objects.create(name='Protected cash desk', account_type=PaymentAccount.Type.CASH)
        payment = Payment.objects.create(
            student=self.student,
            account=account,
            amount=Decimal('10.00'),
            received_at=timezone.now(),
            status=Payment.Status.CONFIRMED,
            reference='INV-PAY-003',
        )
        PaymentAllocation.objects.create(payment=payment, invoice=invoice, amount=Decimal('10.00'))
        with self.assertRaises(ValidationError):
            invoice.cancel()

    def test_discount_form_requires_permission(self):
        user = get_user_model().objects.create_user(username='accounts-user')
        form = InvoiceItemForm(data={
            'kind': InvoiceItem.Kind.DISCOUNT,
            'category': '',
            'description': 'Bursary',
            'quantity': '1',
            'unit_price': '25.00',
        }, user=user)
        self.assertFalse(form.is_valid())

    def test_invoice_create_and_bulk_pages_are_staff_protected(self):
        user = get_user_model().objects.create_superuser(
            username='invoice-admin', email='invoice-admin@example.com', password='GoodPassword123!',
        )
        self.client.force_login(user)
        response = self.client.get(reverse('fees:invoice_create'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Invoice items')
        response = self.client.get(reverse('fees:invoice_bulk_create'))
        self.assertEqual(response.status_code, 200)

    def test_individual_invoice_view_issues_from_line_items(self):
        user = get_user_model().objects.create_superuser(
            username='invoice-creator', email='creator@example.com', password='GoodPassword123!',
        )
        self.client.force_login(user)
        response = self.client.post(reverse('fees:invoice_create'), {
            'student': self.student.pk,
            'academic_year': self.year.pk,
            'term': self.term.pk,
            'issue_date': self.term.starts_on.isoformat(),
            'due_date': self.term.starts_on.isoformat(),
            'notes': '',
            'items-TOTAL_FORMS': '1',
            'items-INITIAL_FORMS': '0',
            'items-MIN_NUM_FORMS': '1',
            'items-MAX_NUM_FORMS': '1000',
            'items-0-kind': InvoiceItem.Kind.CHARGE,
            'items-0-category': self.category.pk,
            'items-0-description': 'Tuition',
            'items-0-quantity': '1',
            'items-0-unit_price': '100.00',
            'items-0-DELETE': '',
        })
        self.assertEqual(response.status_code, 302, response.context)
        invoice = Invoice.objects.get(student=self.student, term=self.term)
        self.assertEqual(invoice.status, Invoice.Status.ISSUED)
        self.assertEqual(invoice.total_amount, Decimal('100.00'))

        detail = self.client.get(reverse('fees:invoice_detail', args=[invoice.pk]))
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, invoice.invoice_number)
        self.assertContains(detail, 'GH₵ 100.00')
        invoice_list = self.client.get(reverse('fees:invoice_list'))
        self.assertEqual(invoice_list.status_code, 200)
        self.assertContains(invoice_list, invoice.invoice_number)
        print_response = self.client.get(reverse('fees:invoice_print', args=[invoice.pk]))
        self.assertEqual(print_response.status_code, 200)
        self.assertContains(print_response, 'Global Virgins School Fees')

    def test_invoice_cancellation_view_requires_post_and_cancel_permission(self):
        user = get_user_model().objects.create_superuser(
            username='invoice-canceller', email='canceller@example.com', password='GoodPassword123!',
        )
        self.client.force_login(user)
        invoice = self.make_invoice()
        invoice.issue()
        path = reverse('fees:invoice_cancel', args=[invoice.pk])

        response = self.client.get(path)
        self.assertEqual(response.status_code, 405)
        response = self.client.post(path)
        self.assertEqual(response.status_code, 302)
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, Invoice.Status.CANCELLED)


class BulkInvoiceTests(TestCase):
    def test_class_generation_applies_structures_and_skips_duplicates(self):
        year = AcademicYear.objects.create(
            name='2026/2027', starts_on=date(2026, 9, 1), ends_on=date(2027, 7, 31),
        )
        term = Term.objects.create(
            academic_year=year,
            name=Term.Name.FIRST,
            starts_on=date(2026, 9, 1),
            ends_on=date(2026, 12, 20),
        )
        category = FeeCategory.objects.create(name='Class Tuition')
        optional_category = FeeCategory.objects.create(name='Optional ICT')
        FeeStructure.objects.create(
            category=category,
            academic_year=year,
            term=term,
            class_or_grade='Primary 5',
            amount=Decimal('500.00'),
            is_mandatory=True,
        )
        FeeStructure.objects.create(
            category=optional_category,
            academic_year=year,
            term=term,
            class_or_grade='Primary 5',
            amount=Decimal('40.00'),
            is_mandatory=False,
        )
        students = [
            Student.objects.create(student_id='BULK-001', first_name='Nana', last_name='One', class_or_grade='Primary 5'),
            Student.objects.create(student_id='BULK-002', first_name='Nana', last_name='Two', class_or_grade='Primary 5'),
        ]
        kwargs = {
            'academic_year': year,
            'term': term,
            'class_or_grade': 'Primary 5',
            'issue_date': date(2026, 9, 1),
            'due_date': date(2026, 10, 1),
        }

        result = generate_class_invoices(**kwargs)
        self.assertEqual(result, {'created': 2, 'skipped': 0})
        for student in students:
            invoice = Invoice.objects.get(student=student, term=term)
            self.assertEqual(invoice.total_amount, Decimal('500.00'))
            self.assertEqual(invoice.items.count(), 1)
            self.assertEqual(invoice.status, Invoice.Status.ISSUED)

        second_run = generate_class_invoices(**kwargs)
        self.assertEqual(second_run, {'created': 0, 'skipped': 2})

    def test_individual_fee_structure_lookup_returns_matching_class_fees(self):
        year = AcademicYear.objects.create(
            name='2026/2027', starts_on=date(2026, 9, 1), ends_on=date(2027, 7, 31),
        )
        term = Term.objects.create(
            academic_year=year,
            name=Term.Name.FIRST,
            starts_on=date(2026, 9, 1),
            ends_on=date(2026, 12, 20),
        )
        category = FeeCategory.objects.create(name='Lookup Tuition')
        FeeStructure.objects.create(
            category=category,
            academic_year=year,
            term=term,
            class_or_grade='Primary 5',
            amount=Decimal('500.00'),
        )
        student = Student.objects.create(
            student_id='LOOKUP-001',
            first_name='Abena',
            last_name='Doe',
            class_or_grade='Primary 5',
        )
        user = get_user_model().objects.create_superuser(
            username='lookup-admin', email='lookup@example.com', password='GoodPassword123!',
        )
        self.client.force_login(user)
        response = self.client.get(reverse('fees:fee_structure_lookup'), {
            'student': student.pk,
            'academic_year': year.pk,
            'term': term.pk,
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['structures'][0]['unit_price'], '500.00')
