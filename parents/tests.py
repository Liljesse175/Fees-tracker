from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import AcademicYear, Term
from fees.models import FeeCategory, Invoice, InvoiceItem
from students.models import Student
from .models import ParentProfile, ParentStudent


class ParentPortalAccessTests(TestCase):
    def setUp(self):
        today = timezone.localdate()
        year = AcademicYear.objects.create(
            name='2030/2031', starts_on=date(2030, 9, 1), ends_on=date(2031, 7, 31),
        )
        term = Term.objects.create(
            academic_year=year, name=Term.Name.FIRST,
            starts_on=date(2030, 9, 1), ends_on=date(2030, 12, 20),
        )
        category = FeeCategory.objects.create(name='Parent portal test tuition')
        self.student_a = Student.objects.create(
            student_id='PARENT-A', first_name='Kojo', last_name='Mensah', class_or_grade='Form 2A',
        )
        self.student_b = Student.objects.create(
            student_id='PARENT-B', first_name='Ama', last_name='Owusu', class_or_grade='Form 1B',
        )
        self.invoice_a = self.make_invoice(year, term, category, self.student_a, today, 'PARENT-INV-A')
        self.invoice_b = self.make_invoice(year, term, category, self.student_b, today, 'PARENT-INV-B')
        user_model = get_user_model()
        user_a = user_model.objects.create_user(
            username='parent-a', password='GoodPassword123!', first_name='Mr', last_name='Mensah',
        )
        user_b = user_model.objects.create_user(
            username='parent-b', password='GoodPassword123!', first_name='Mrs', last_name='Owusu',
        )
        self.parent_a = ParentProfile.objects.create(user=user_a, is_approved=True)
        self.parent_b = ParentProfile.objects.create(user=user_b, is_approved=True)
        ParentStudent.objects.create(parent=self.parent_a, student=self.student_a, relationship='Father')
        ParentStudent.objects.create(parent=self.parent_b, student=self.student_b, relationship='Mother')

    def make_invoice(self, year, term, category, student, today, number):
        invoice = Invoice.objects.create(
            student=student, academic_year=year, term=term, invoice_number=number,
            issue_date=today, due_date=today + timedelta(days=30),
        )
        InvoiceItem.objects.create(
            invoice=invoice, category=category, description='Tuition', quantity=1,
            unit_price=Decimal('250.00'),
        )
        invoice.issue()
        return invoice

    def test_parent_dashboard_only_shows_linked_children_and_invoices(self):
        self.client.force_login(self.parent_a.user)
        response = self.client.get(reverse('parents:dashboard'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'PARENT-A')
        self.assertContains(response, 'PARENT-INV-A')
        self.assertNotContains(response, 'PARENT-B')
        self.assertNotContains(response, 'PARENT-INV-B')
        self.assertEqual(response.context['outstanding'], Decimal('250.00'))

    def test_parent_cannot_open_another_family_invoice_by_id(self):
        self.client.force_login(self.parent_a.user)
        response = self.client.get(reverse('parents:invoice_detail', args=[self.invoice_b.pk]))
        self.assertEqual(response.status_code, 404)

    def test_parent_cannot_access_portal_when_not_approved(self):
        self.parent_a.is_approved = False
        self.parent_a.save(update_fields=['is_approved'])
        self.client.force_login(self.parent_a.user)
        response = self.client.get(reverse('parents:dashboard'))
        self.assertEqual(response.status_code, 403)

    def test_parent_models_are_available_in_their_own_admin_section(self):
        admin = get_user_model().objects.create_superuser(
            username='portal-admin', email='portal-admin@example.com', password='GoodPassword123!',
        )
        self.client.force_login(admin)
        response = self.client.get(reverse('admin:index'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Parents')
        self.assertContains(response, 'Parent profiles')
        self.assertContains(response, 'Parent students')
