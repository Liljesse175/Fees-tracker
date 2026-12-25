from decimal import Decimal, InvalidOperation
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from fees.models import Invoice
from .models import Payment, PaymentAccount, PaymentAllocation, StudentCreditTransaction
from .gateways.hubtel import HubtelError, get_transaction_status, initialize_checkout


@transaction.atomic
def record_manual_payment(*, cleaned_data, allocations, user):
    payment = Payment.objects.create(
        student=cleaned_data['student'], account=cleaned_data['account'],
        method=cleaned_data['method'], amount=cleaned_data['amount'],
        received_at=cleaned_data['received_at'],
        reference=cleaned_data.get('reference') or f"PAY-{uuid4().hex[:16].upper()}",
        status=Payment.Status.CONFIRMED, recorded_by=user, notes=cleaned_data.get('notes', ''),
    )
    rows = list(allocations)
    if sum((row['amount'] for row in rows), start=payment.amount * 0) > payment.amount:
        raise ValidationError('The allocation total cannot exceed the payment amount.')
    locked_invoices = {
        invoice.pk: invoice for invoice in Invoice.objects.select_for_update().filter(
            pk__in=[row['invoice'].pk for row in rows],
        ).order_by('pk')
    }
    for row in rows:
        invoice = locked_invoices.get(row['invoice'].pk)
        if not invoice or invoice.student_id != payment.student_id:
            raise ValidationError('Every allocated invoice must belong to the selected student.')
        if invoice.status != Invoice.Status.ISSUED:
            raise ValidationError(f'{invoice.invoice_number} is not an issued invoice.')
        if row['amount'] > invoice.balance_available:
            raise ValidationError(f'Allocation to {invoice.invoice_number} exceeds its remaining balance.')
        PaymentAllocation.objects.create(payment=payment, invoice=invoice, amount=row['amount'])
    transaction.on_commit(lambda: _notify_parent_payment(payment.pk))
    return payment


def _notify_parent_payment(payment_id):
    from .notifications import notify_payment_confirmed

    notify_payment_confirmed(payment_id)


@transaction.atomic
def create_hubtel_payment(*, student, account, user, invoice_id=None, amount=None):
    student = type(student).objects.select_for_update().get(pk=student.pk)
    if account.account_type != PaymentAccount.Type.HUBTEL or not account.is_active:
        raise ValidationError('Select an active Hubtel payment account.')
    if account.currency != settings.DEFAULT_CURRENCY:
        raise ValidationError('The Hubtel account currency must match the school currency.')
    invoice = None
    if invoice_id is not None:
        invoice = Invoice.objects.select_for_update().select_related('student').get(pk=invoice_id)
        if invoice.student_id != student.pk or invoice.status != Invoice.Status.ISSUED:
            raise ValidationError('Online payments can only be started for the selected student’s issued invoice.')
        amount = invoice.balance_available if amount is None else Decimal(str(amount))
        if amount > invoice.balance_available:
            raise ValidationError('The payment amount cannot exceed the selected invoice balance.')
    elif amount is not None:
        amount = Decimal(str(amount))
    else:
        raise ValidationError('Enter a payment amount.')
    if amount != amount.quantize(Decimal('0.01')):
        raise ValidationError('Payment amounts can have no more than two decimal places.')
    if amount <= Decimal('0.00'):
        raise ValidationError('Enter an amount greater than zero.')
    payment = Payment.objects.create(
        student=student, account=account, method=Payment.Method.HUBTEL, amount=amount,
        received_at=timezone.now(), status=Payment.Status.PENDING,
        reference=f'HUB-{uuid4().hex[:28].upper()}', recorded_by=user,
        notes='Hubtel checkout initiated.' if invoice else 'Parent account payment; allocate to outstanding fees and carry forward any credit.',
    )
    if invoice:
        PaymentAllocation.objects.create(payment=payment, invoice=invoice, amount=amount)
    return payment


@transaction.atomic
def allocate_confirmed_payment(payment_id):
    payment = Payment.objects.select_for_update().select_related('student').get(pk=payment_id)
    if payment.status != Payment.Status.CONFIRMED:
        raise ValidationError('Only confirmed payments can be allocated.')
    if payment.allocations.exists() or payment.credit_transactions.filter(kind=StudentCreditTransaction.Kind.CREDIT).exists():
        return payment

    invoices = list(Invoice.objects.select_for_update().filter(
        student_id=payment.student_id,
        status=Invoice.Status.ISSUED,
    ).select_related('academic_year', 'term').order_by(
        'academic_year__starts_on', 'term__starts_on', 'due_date', 'pk',
    ))
    remaining = payment.amount
    for invoice in invoices:
        available = invoice.balance_available
        if available <= Decimal('0.00'):
            continue
        allocation_amount = min(available, remaining)
        PaymentAllocation.objects.create(
            payment=payment,
            invoice=invoice,
            amount=allocation_amount,
        )
        remaining -= allocation_amount
        if remaining <= Decimal('0.00'):
            break

    if remaining > Decimal('0.00'):
        StudentCreditTransaction.objects.create(
            student=payment.student,
            payment=payment,
            kind=StudentCreditTransaction.Kind.CREDIT,
            amount=remaining,
            notes='Payment remainder carried forward to the student fee account.',
        )
    return payment


@transaction.atomic
def apply_student_credit_to_invoice(invoice_id):
    invoice_snapshot = Invoice.objects.select_related('student').get(pk=invoice_id)
    credit_payment_ids = StudentCreditTransaction.objects.filter(
        student_id=invoice_snapshot.student_id,
        kind=StudentCreditTransaction.Kind.CREDIT,
    ).values_list('payment_id', flat=True)
    list(Payment.objects.select_for_update().filter(pk__in=credit_payment_ids).order_by('pk'))
    invoice = Invoice.objects.select_for_update().select_related('student').get(pk=invoice_id)
    if invoice.status != Invoice.Status.ISSUED:
        return Decimal('0.00')
    credits = StudentCreditTransaction.objects.select_for_update().filter(
        student_id=invoice.student_id,
        kind=StudentCreditTransaction.Kind.CREDIT,
    ).select_related('payment').order_by('created_at', 'pk')
    applied_total = Decimal('0.00')
    for credit in credits:
        already_applied = credit.applications.aggregate(total=models.Sum('amount'))['total'] or Decimal('0.00')
        credit_available = credit.amount - already_applied
        invoice_available = invoice.balance_available
        if credit_available <= Decimal('0.00') or invoice_available <= Decimal('0.00'):
            continue
        amount = min(credit_available, invoice_available)
        PaymentAllocation.objects.create(payment=credit.payment, invoice=invoice, amount=amount)
        StudentCreditTransaction.objects.create(
            student=invoice.student,
            payment=credit.payment,
            source_credit=credit,
            invoice=invoice,
            kind=StudentCreditTransaction.Kind.APPLICATION,
            amount=amount,
            notes=f'Existing student credit applied to {invoice.invoice_number}.',
        )
        transaction.on_commit(
            lambda credit_id=credit.pk, target_invoice_id=invoice.pk, applied_amount=amount:
            _notify_credit_application(credit_id, target_invoice_id, applied_amount)
        )
        applied_total += amount
    return applied_total


def _notify_credit_application(credit_id, invoice_id, amount):
    from .notifications import notify_credit_applied

    notify_credit_applied(credit_id, invoice_id, amount)


def get_hubtel_checkout_url(*, payment, email, callback_url, return_url, cancellation_url):
    allocation = payment.allocations.select_related('invoice').first()
    description = f'School fees {allocation.invoice.invoice_number}' if allocation else 'School fees payment'
    try:
        return initialize_checkout(
            amount=payment.amount, description=description,
            callback_url=callback_url, return_url=return_url, cancellation_url=cancellation_url,
            reference=payment.reference, email=email,
            name=f'{payment.student.first_name} {payment.student.last_name}',
        )
    except HubtelError as error:
        fail_hubtel_payment(payment.pk, str(error))
        raise


@transaction.atomic
def fail_hubtel_payment(payment_id, reason):
    payment = Payment.objects.select_for_update().get(pk=payment_id)
    if payment.status == Payment.Status.PENDING:
        reserved_invoice_ids = list(payment.allocations.values_list('invoice_id', flat=True))
        payment.status = Payment.Status.FAILED
        payment.gateway_error = (reason or 'Hubtel transaction was not completed.')[:4000]
        payment.save(update_fields=['status', 'gateway_error'])
        for invoice_id in reserved_invoice_ids:
            transaction.on_commit(lambda target_invoice_id=invoice_id: apply_student_credit_to_invoice(target_invoice_id))
    return payment


def _as_dict(value):
    return value if isinstance(value, dict) else {}


@transaction.atomic
def confirm_hubtel_payment(payment_id, status_data):
    payment = Payment.objects.select_for_update().select_related('account').get(pk=payment_id)
    data = _as_dict(status_data)
    transaction_id = data.get('transactionId') or data.get('TransactionId') or data.get('transaction_id')
    reference = data.get('clientReference') or data.get('ClientReference') or data.get('client_reference')
    if payment.status == Payment.Status.CONFIRMED:
        if str(transaction_id) == payment.gateway_transaction_id:
            return payment
        raise ValidationError('A different Hubtel transaction is already recorded for this payment.')
    if payment.status != Payment.Status.PENDING or payment.method != Payment.Method.HUBTEL:
        raise ValidationError('Only pending Hubtel payments can be confirmed.')
    status = data.get('status') or data.get('Status') or data.get('transactionStatus')
    if status != 'Paid':
        raise ValidationError('Hubtel has not marked this transaction as paid.')
    if reference != payment.reference:
        raise ValidationError('The Hubtel reference does not match this payment.')
    try:
        received_amount = Decimal(str(data.get('amount') or data.get('Amount'))).quantize(Decimal('0.01'))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError('Hubtel did not return a valid transaction amount.')
    if received_amount != payment.amount:
        raise ValidationError('The Hubtel amount does not match the invoice balance.')
    if not transaction_id:
        raise ValidationError('Hubtel did not return a transaction ID.')
    allocations = list(payment.allocations.select_related('invoice'))
    if allocations:
        if len(allocations) != 1 or allocations[0].amount != payment.amount:
            raise ValidationError('The pending payment does not have a valid invoice allocation.')
        invoice = Invoice.objects.select_for_update().get(pk=allocations[0].invoice_id)
        if invoice.status != Invoice.Status.ISSUED or allocations[0].amount > invoice.get_balance_available(excluding_pending_payment_id=payment.pk):
            raise ValidationError('The invoice balance changed while the online payment was in progress.')
    paid_at = parse_datetime(str(data.get('date') or data.get('paymentDate') or '')) or timezone.now()
    if timezone.is_naive(paid_at):
        paid_at = timezone.make_aware(paid_at, timezone.get_current_timezone())
    payment.status = Payment.Status.CONFIRMED
    payment.received_at = paid_at
    payment.gateway_transaction_id = str(transaction_id)
    payment.gateway_channel = str(data.get('paymentType') or data.get('channel') or '')[:40]
    payment.gateway_verified_at = timezone.now()
    payment.gateway_error = ''
    payment.save(update_fields=['status', 'received_at', 'gateway_transaction_id', 'gateway_channel', 'gateway_verified_at', 'gateway_error'])
    if not allocations:
        allocate_confirmed_payment(payment.pk)
    transaction.on_commit(lambda: _notify_parent_payment(payment.pk))
    return payment


def verify_and_confirm_hubtel_payment(reference):
    payment = Payment.objects.filter(reference=reference, method=Payment.Method.HUBTEL).first()
    if not payment:
        raise ValidationError('No local Hubtel payment matches this reference.')
    data = get_transaction_status(reference)
    return confirm_hubtel_payment(payment.pk, data), data
