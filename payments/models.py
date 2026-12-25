from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models, transaction
from django.db.models import Q
from django.utils import timezone
from uuid import uuid4


class PaymentAccount(models.Model):
    class Type(models.TextChoices):
        CASH = 'cash', 'Cash'
        BANK = 'bank', 'Bank'
        MOBILE_MONEY = 'mobile_money', 'Mobile money'
        PAYSTACK = 'paystack', 'Paystack'
        HUBTEL = 'hubtel', 'Hubtel'
        OTHER = 'other', 'Other'

    name = models.CharField(max_length=100, unique=True)
    account_type = models.CharField(max_length=20, choices=Type.choices)
    currency = models.CharField(max_length=3, default=settings.DEFAULT_CURRENCY)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class Payment(models.Model):
    class Method(models.TextChoices):
        CASH = 'cash', 'Cash'
        MOBILE_MONEY = 'mobile_money', 'Mobile money'
        BANK_TRANSFER = 'bank_transfer', 'Bank transfer'
        PAYSTACK = 'paystack', 'Paystack'
        HUBTEL = 'hubtel', 'Hubtel'
        OTHER = 'other', 'Other'

    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        CONFIRMED = 'confirmed', 'Confirmed'
        FAILED = 'failed', 'Failed'
        REVERSED = 'reversed', 'Reversed'

    student = models.ForeignKey('students.Student', on_delete=models.PROTECT, related_name='payments')
    account = models.ForeignKey(PaymentAccount, on_delete=models.PROTECT, related_name='payments')
    method = models.CharField(max_length=20, choices=Method.choices, default=Method.OTHER)
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    received_at = models.DateTimeField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    reference = models.CharField(max_length=100, unique=True, null=True, blank=True)
    gateway_transaction_id = models.CharField(max_length=100, unique=True, null=True, blank=True)
    gateway_channel = models.CharField(max_length=40, blank=True)
    gateway_verified_at = models.DateTimeField(null=True, blank=True)
    gateway_error = models.TextField(blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='recorded_fee_payments')
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-received_at', '-id']
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name='payment_amount_positive')]
        permissions = [('reverse_payment', 'Can reverse confirmed payments')]

    @property
    def allocated_amount(self):
        return self.allocations.filter(
            payment__status__in=(self.Status.PENDING, self.Status.CONFIRMED),
        ).aggregate(total=models.Sum('amount'))['total'] or Decimal('0.00')

    @property
    def student_credit_amount(self):
        credited = self.credit_transactions.filter(
            kind=StudentCreditTransaction.Kind.CREDIT,
        ).aggregate(total=models.Sum('amount'))['total'] or Decimal('0.00')
        applied = self.credit_transactions.filter(
            kind=StudentCreditTransaction.Kind.APPLICATION,
        ).aggregate(total=models.Sum('amount'))['total'] or Decimal('0.00')
        return max(Decimal('0.00'), credited - applied)

    @property
    def unallocated_amount(self):
        return max(Decimal('0.00'), self.amount - self.allocated_amount - self.student_credit_amount)

    def __str__(self):
        return self.reference or f'Payment {self.pk}'

    def save(self, *args, **kwargs):
        if self.pk:
            previous = Payment.objects.get(pk=self.pk)
            changed_fields = {
                field.name
                for field in self._meta.concrete_fields
                if not field.primary_key
                and getattr(previous, field.attname) != getattr(self, field.attname)
            }
            valid_gateway_confirmation = (
                previous.status == self.Status.PENDING
                and self.status == self.Status.CONFIRMED
                and self.method in (self.Method.PAYSTACK, self.Method.HUBTEL)
                and bool(self.gateway_transaction_id)
                and self.gateway_verified_at is not None
            )
            valid_gateway_failure = (
                previous.status == self.Status.PENDING
                and self.status == self.Status.FAILED
                and self.method in (self.Method.PAYSTACK, self.Method.HUBTEL)
            )
            valid_reversal = (
                previous.status == self.Status.CONFIRMED
                and self.status == self.Status.REVERSED
                and PaymentReversal.objects.filter(payment_id=self.pk).exists()
            )
            if valid_gateway_confirmation:
                allowed_changes = {
                    'status', 'received_at', 'gateway_transaction_id', 'gateway_channel',
                    'gateway_verified_at', 'gateway_error',
                }
            elif valid_gateway_failure:
                allowed_changes = {'status', 'gateway_error'}
            elif valid_reversal:
                allowed_changes = {'status'}
            else:
                allowed_changes = set()
            if changed_fields and not changed_fields.issubset(allowed_changes):
                raise ValidationError('Recorded payment details are immutable.')
            if 'status' in changed_fields and not allowed_changes:
                raise ValidationError('Payment status changes must use the approved payment workflow.')
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('Payments cannot be deleted. Reverse a payment to correct it.')


class PaymentAllocation(models.Model):
    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name='allocations')
    invoice = models.ForeignKey('fees.Invoice', on_delete=models.PROTECT, related_name='allocations')
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    allocated_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['allocated_at', 'id']
        constraints = [
            models.UniqueConstraint(fields=['payment', 'invoice'], name='unique_payment_invoice_allocation'),
            models.CheckConstraint(condition=Q(amount__gt=0), name='allocation_amount_positive'),
        ]

    def clean(self):
        if not self.payment_id or not self.invoice_id:
            return
        is_manual_confirmation = self.payment.status == Payment.Status.CONFIRMED
        is_online_reservation = (
            self.payment.status == Payment.Status.PENDING
            and self.payment.method in (Payment.Method.PAYSTACK, Payment.Method.HUBTEL)
        )
        if not (is_manual_confirmation or is_online_reservation):
            raise ValidationError({'payment': 'Allocations require a confirmed manual payment or pending online checkout.'})
        if self.invoice.student_id != self.payment.student_id:
            raise ValidationError({'invoice': 'The invoice must belong to the payment student.'})
        if self.invoice.status != 'issued':
            raise ValidationError({'invoice': 'Payments can only be allocated to issued invoices.'})
        existing = PaymentAllocation.objects.filter(payment_id=self.payment_id)
        if self.pk:
            existing = existing.exclude(pk=self.pk)
        allocated = existing.aggregate(total=models.Sum('amount'))['total'] or Decimal('0.00')
        if allocated + self.amount > self.payment.amount:
            raise ValidationError({'amount': 'Allocations cannot exceed the payment amount.'})
        if not self.pk and self.amount > self.invoice.balance_available:
            raise ValidationError({'amount': 'Allocation exceeds the invoice balance available.'})

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError('Payment allocations cannot be edited.')
        with transaction.atomic():
            self.payment = Payment.objects.select_for_update().get(pk=self.payment_id)
            self.invoice = type(self.invoice).objects.select_for_update().get(pk=self.invoice_id)
            self.full_clean()
            return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('Payment allocations cannot be deleted.')

    def __str__(self):
        return f'{self.payment} → {self.invoice}: {self.amount}'


class StudentCreditTransaction(models.Model):
    class Kind(models.TextChoices):
        CREDIT = 'credit', 'Credit received'
        APPLICATION = 'application', 'Credit applied to invoice'

    student = models.ForeignKey('students.Student', on_delete=models.PROTECT, related_name='credit_transactions')
    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name='credit_transactions')
    source_credit = models.ForeignKey(
        'self', on_delete=models.PROTECT, null=True, blank=True, related_name='applications',
    )
    invoice = models.ForeignKey('fees.Invoice', on_delete=models.PROTECT, null=True, blank=True, related_name='credit_transactions')
    kind = models.CharField(max_length=16, choices=Kind.choices)
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    created_at = models.DateTimeField(auto_now_add=True)
    notes = models.CharField(max_length=240, blank=True)

    class Meta:
        ordering = ['created_at', 'id']
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name='student_credit_amount_positive'),
            models.UniqueConstraint(
                fields=['payment'], condition=Q(kind='credit'), name='one_student_credit_per_payment',
            ),
            models.UniqueConstraint(
                fields=['source_credit', 'invoice'], condition=Q(kind='application'),
                name='unique_credit_application_per_invoice',
            ),
        ]

    def clean(self):
        if self.kind == self.Kind.CREDIT:
            if self.invoice_id or self.source_credit_id:
                raise ValidationError('A new student credit cannot point to an invoice or another credit.')
            if self.payment_id and self.payment.status != Payment.Status.CONFIRMED:
                raise ValidationError('Student credit can only be created from a confirmed payment.')
            if self.payment_id and self.student_id != self.payment.student_id:
                raise ValidationError('The credit student must match the payment student.')
        elif self.kind == self.Kind.APPLICATION:
            if not self.invoice_id or not self.source_credit_id:
                raise ValidationError('A credit application must identify its source credit and invoice.')
            if self.source_credit.kind != self.Kind.CREDIT:
                raise ValidationError('Credit applications must refer to a credit received transaction.')
            if self.payment_id != self.source_credit.payment_id or self.student_id != self.source_credit.student_id:
                raise ValidationError('The application must retain its original student and payment.')
            if self.invoice.student_id != self.student_id:
                raise ValidationError('Student credit can only be applied to that student’s invoice.')
            if self.invoice.status != 'issued':
                raise ValidationError('Student credit can only be applied to an issued invoice.')
            applied = self.source_credit.applications.exclude(pk=self.pk).aggregate(total=models.Sum('amount'))['total'] or Decimal('0.00')
            if applied + self.amount > self.source_credit.amount:
                raise ValidationError('Credit applications cannot exceed the original credit balance.')
        else:
            raise ValidationError({'kind': 'Choose a valid student credit transaction type.'})

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError('Student credit entries are immutable. Add a correcting ledger entry instead.')
        with transaction.atomic():
            self.payment = Payment.objects.select_for_update().get(pk=self.payment_id)
            self.student = type(self.student).objects.select_for_update().get(pk=self.student_id)
            if self.invoice_id:
                self.invoice = type(self.invoice).objects.select_for_update().get(pk=self.invoice_id)
            self.full_clean()
            return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('Student credit entries cannot be deleted.')

    def __str__(self):
        return f'{self.get_kind_display()}: {self.student} GH₵ {self.amount}'


class PaymentReversal(models.Model):
    payment = models.OneToOneField(Payment, on_delete=models.PROTECT, related_name='reversal')
    reversed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='reversed_fee_payments')
    reason = models.TextField()
    reversed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-reversed_at', '-id']

    def __str__(self):
        return f'Reversal of {self.payment}'


@transaction.atomic
def reverse_payment(payment_id, user, reason):
    payment = Payment.objects.select_for_update().get(pk=payment_id)
    if payment.status != Payment.Status.CONFIRMED:
        raise ValidationError('Only confirmed payments can be reversed.')
    if payment.credit_transactions.exists():
        raise ValidationError('This payment has fee credit ledger entries. Reconcile the credit before reversing the payment.')
    reason = (reason or '').strip()
    if not reason:
        raise ValidationError('Provide a reason for reversing this payment.')
    PaymentReversal.objects.create(payment=payment, reversed_by=user, reason=reason)
    payment.status = Payment.Status.REVERSED
    payment.save(update_fields=['status'])
    return payment
