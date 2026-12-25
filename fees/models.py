from decimal import Decimal
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models, transaction
from django.db.models import Case, DecimalField, ExpressionWrapper, F, Q, Sum, Value, When
from django.utils import timezone


class FeeCategory(models.Model):
    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']
        verbose_name_plural = 'fee categories'

    def __str__(self):
        return self.name


class FeeStructure(models.Model):
    category = models.ForeignKey(FeeCategory, on_delete=models.PROTECT, related_name='structures')
    academic_year = models.ForeignKey('core.AcademicYear', on_delete=models.PROTECT, related_name='fee_structures')
    term = models.ForeignKey('core.Term', on_delete=models.PROTECT, related_name='fee_structures')
    class_or_grade = models.CharField('class or grade', max_length=100)
    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0.01'))],
    )
    is_mandatory = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['academic_year__starts_on', 'term__starts_on', 'class_or_grade', 'category__name']
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name='fee_structure_amount_positive'),
            models.UniqueConstraint(
                fields=['category', 'term', 'class_or_grade'],
                name='unique_fee_structure_per_class_term',
            ),
        ]
        indexes = [
            models.Index(fields=['academic_year', 'term', 'class_or_grade'], name='fee_structure_scope_idx'),
        ]

    def clean(self):
        if self.term_id and self.academic_year_id and self.term.academic_year_id != self.academic_year_id:
            raise ValidationError({'term': 'The selected term must belong to the selected academic year.'})

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.category} · {self.class_or_grade} · {self.term}'


class Invoice(models.Model):
    class Status(models.TextChoices):
        DRAFT = 'draft', 'Draft'
        ISSUED = 'issued', 'Issued'
        CANCELLED = 'cancelled', 'Cancelled'

    class PaymentStatus(models.TextChoices):
        DRAFT = 'draft', 'Draft'
        UNPAID = 'unpaid', 'Unpaid'
        PARTIALLY_PAID = 'partially_paid', 'Partially paid'
        PAID = 'paid', 'Paid'
        OVERDUE = 'overdue', 'Overdue'
        CANCELLED = 'cancelled', 'Cancelled'

    student = models.ForeignKey('students.Student', on_delete=models.PROTECT, related_name='invoices')
    academic_year = models.ForeignKey('core.AcademicYear', on_delete=models.PROTECT, related_name='invoices')
    term = models.ForeignKey('core.Term', on_delete=models.PROTECT, related_name='invoices')
    invoice_number = models.CharField(max_length=40, unique=True, blank=True)
    issue_date = models.DateField(default=timezone.localdate)
    due_date = models.DateField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['due_date', 'invoice_number']
        indexes = [
            models.Index(fields=['academic_year', 'term', 'status'], name='invoice_period_status_idx'),
            models.Index(fields=['student', 'status'], name='invoice_student_status_idx'),
        ]
        permissions = [
            ('apply_invoice_discount', 'Can apply invoice discounts'),
            ('cancel_invoice', 'Can cancel invoices'),
        ]

    def clean(self):
        errors = {}
        if self.term_id and self.academic_year_id and self.term.academic_year_id != self.academic_year_id:
            errors['term'] = 'The selected term must belong to the selected academic year.'
        if self.issue_date and self.due_date and self.due_date < self.issue_date:
            errors['due_date'] = 'The due date must be on or after the issue date.'
        if self.status == self.Status.ISSUED and self.pk and self.total_amount <= Decimal('0.00'):
            errors['status'] = 'An issued invoice must have a positive total.'
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if not self.invoice_number:
            self.invoice_number = f'INV-{uuid4().hex.upper()}'
        if not self.pk and self.status == self.Status.ISSUED:
            raise ValidationError('Create an invoice as a draft, add items, then issue it.')
        if self.pk:
            previous = Invoice.objects.get(pk=self.pk)
            if previous.status == self.Status.CANCELLED:
                raise ValidationError('Cancelled invoices cannot be changed.')
            if previous.status == self.Status.ISSUED:
                changed = any(
                    getattr(previous, field.attname) != getattr(self, field.attname)
                    for field in self._meta.concrete_fields
                    if not field.primary_key and field.name != 'status'
                )
                if self.status != self.Status.CANCELLED or changed:
                    raise ValidationError('Issued invoices are locked. Cancel the invoice before correcting it.')
                if self.amount_paid > Decimal('0.00'):
                    raise ValidationError('An invoice with confirmed payments cannot be cancelled.')
                if self.pending_payment_amount > Decimal('0.00'):
                    raise ValidationError('An invoice with a pending online payment cannot be cancelled.')
        self.full_clean()
        return super().save(*args, **kwargs)

    @property
    def total_amount(self):
        quantity_times_price = ExpressionWrapper(
            F('quantity') * F('unit_price'),
            output_field=DecimalField(max_digits=16, decimal_places=2),
        )
        signed_line_total = Case(
            When(
                kind=InvoiceItem.Kind.DISCOUNT,
                then=ExpressionWrapper(quantity_times_price * Value(-1), output_field=DecimalField(max_digits=16, decimal_places=2)),
            ),
            default=quantity_times_price,
            output_field=DecimalField(max_digits=16, decimal_places=2),
        )
        return self.items.aggregate(total=Sum(signed_line_total))['total'] or Decimal('0.00')

    @property
    def amount_paid(self):
        return self.allocations.filter(payment__status='confirmed').aggregate(total=models.Sum('amount'))['total'] or Decimal('0.00')

    @property
    def balance_due(self):
        if self.status == self.Status.CANCELLED:
            return Decimal('0.00')
        return max(Decimal('0.00'), self.total_amount - self.amount_paid)

    @property
    def pending_payment_amount(self):
        return self.allocations.filter(payment__status='pending').aggregate(
            total=models.Sum('amount'),
        )['total'] or Decimal('0.00')

    def get_balance_available(self, *, excluding_pending_payment_id=None):
        pending_allocations = self.allocations.filter(payment__status='pending')
        if excluding_pending_payment_id is not None:
            pending_allocations = pending_allocations.exclude(payment_id=excluding_pending_payment_id)
        reserved = pending_allocations.aggregate(total=models.Sum('amount'))['total'] or Decimal('0.00')
        return max(Decimal('0.00'), self.balance_due - reserved)

    @property
    def balance_available(self):
        return self.get_balance_available()

    @property
    def payment_status(self):
        if self.status == self.Status.CANCELLED:
            return self.PaymentStatus.CANCELLED
        if self.status == self.Status.DRAFT:
            return self.PaymentStatus.DRAFT
        if self.total_amount > Decimal('0.00') and self.amount_paid >= self.total_amount:
            return self.PaymentStatus.PAID
        if self.due_date < timezone.localdate() and self.balance_due > Decimal('0.00'):
            return self.PaymentStatus.OVERDUE
        if self.amount_paid > Decimal('0.00'):
            return self.PaymentStatus.PARTIALLY_PAID
        return self.PaymentStatus.UNPAID

    def get_payment_status_display(self):
        return self.PaymentStatus(self.payment_status).label

    @transaction.atomic
    def issue(self):
        invoice = Invoice.objects.select_for_update().get(pk=self.pk)
        if invoice.status != self.Status.DRAFT:
            raise ValidationError('Only draft invoices can be issued.')
        if not invoice.items.filter(kind=InvoiceItem.Kind.CHARGE).exists():
            raise ValidationError('Add at least one charge before issuing an invoice.')
        if invoice.total_amount <= Decimal('0.00'):
            raise ValidationError('An invoice total must be greater than zero.')
        invoice.status = self.Status.ISSUED
        invoice.save()
        from payments.services import apply_student_credit_to_invoice

        transaction.on_commit(lambda: apply_student_credit_to_invoice(invoice.pk))
        self.status = invoice.status
        return self

    @transaction.atomic
    def cancel(self):
        invoice = Invoice.objects.select_for_update().get(pk=self.pk)
        if invoice.status == self.Status.CANCELLED:
            return invoice
        if invoice.amount_paid > Decimal('0.00'):
            raise ValidationError('An invoice with confirmed payments cannot be cancelled.')
        if invoice.pending_payment_amount > Decimal('0.00'):
            raise ValidationError('An invoice with a pending online payment cannot be cancelled.')
        invoice.status = self.Status.CANCELLED
        invoice.save()
        self.status = invoice.status
        return self

    def __str__(self):
        return self.invoice_number


class InvoiceItem(models.Model):
    class Kind(models.TextChoices):
        CHARGE = 'charge', 'Charge'
        DISCOUNT = 'discount', 'Discount'

    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name='items')
    category = models.ForeignKey(FeeCategory, on_delete=models.PROTECT, related_name='invoice_items', null=True, blank=True)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.CHARGE)
    description = models.CharField(max_length=200)
    quantity = models.PositiveIntegerField(default=1, validators=[MinValueValidator(1)])
    unit_price = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])

    class Meta:
        ordering = ['id']
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gt=0), name='invoice_item_quantity_positive'),
            models.CheckConstraint(condition=Q(unit_price__gt=0), name='invoice_item_unit_price_positive'),
        ]

    def clean(self):
        if self.kind == self.Kind.CHARGE and not self.category_id:
            raise ValidationError({'category': 'Select a fee category for a charge.'})
        if self.kind == self.Kind.DISCOUNT and self.category_id:
            raise ValidationError({'category': 'Discount lines should not be assigned a fee category.'})
        if self.invoice_id and self.invoice.status != Invoice.Status.DRAFT:
            raise ValidationError({'invoice': 'Items can only be changed while an invoice is a draft.'})

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.invoice.status != Invoice.Status.DRAFT:
            raise ValidationError('Items can only be removed from a draft invoice.')
        return super().delete(*args, **kwargs)

    @property
    def line_total(self):
        amount = Decimal(self.quantity) * self.unit_price
        if self.kind == self.Kind.DISCOUNT:
            return -amount
        return amount

    def __str__(self):
        return f'{self.description}: {self.line_total}'
