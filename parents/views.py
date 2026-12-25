from decimal import Decimal
from datetime import timedelta
import logging

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from fees.models import Invoice
from payments.gateways.hubtel import HubtelError, get_transaction_status
from payments.models import Payment, PaymentAccount, StudentCreditTransaction
from payments.services import confirm_hubtel_payment, create_hubtel_payment, fail_hubtel_payment, get_hubtel_checkout_url
from .forms import ParentPaymentForm, ParentProfileForm
from .models import ParentProfile
from .permissions import has_parent_portal_access


logger = logging.getLogger(__name__)


def _parent_profile(user):
    if not has_parent_portal_access(user):
        raise PermissionDenied
    return user.parent_profile


def _portal_context(profile):
    return {'profile': profile, 'unread_count': profile.notifications.filter(read_at__isnull=True).count()}


def _linked_invoices(profile):
    return Invoice.objects.filter(
        student__parent_links__parent=profile,
        status=Invoice.Status.ISSUED,
    ).select_related('student', 'academic_year', 'term').distinct()


def _student_credit_balances(profile):
    student_ids = list(profile.students.values_list('pk', flat=True))
    balances = {student_id: Decimal('0.00') for student_id in student_ids}
    received = StudentCreditTransaction.objects.filter(
        student_id__in=student_ids,
        kind=StudentCreditTransaction.Kind.CREDIT,
    ).values('student_id').annotate(total=Sum('amount'))
    applied = StudentCreditTransaction.objects.filter(
        student_id__in=student_ids,
        kind=StudentCreditTransaction.Kind.APPLICATION,
    ).values('student_id').annotate(total=Sum('amount'))
    for row in received:
        balances[row['student_id']] += row['total']
    for row in applied:
        balances[row['student_id']] -= row['total']
    return balances


@login_required
def dashboard(request):
    profile = _parent_profile(request.user)
    children = list(profile.students.order_by('last_name', 'first_name'))
    credit_balances = _student_credit_balances(profile)
    invoices = _linked_invoices(profile)
    total_fees = sum((invoice.total_amount for invoice in invoices), Decimal('0.00'))
    total_paid = sum((invoice.amount_paid for invoice in invoices), Decimal('0.00'))
    context = {
        **_portal_context(profile),
        'children': [{'student': child, 'credit': credit_balances.get(child.pk, Decimal('0.00'))} for child in children],
        'credit_balances': credit_balances,
        'total_credit': sum(credit_balances.values(), Decimal('0.00')),
        'total_fees': total_fees,
        'total_paid': total_paid,
        'outstanding': max(Decimal('0.00'), total_fees - total_paid),
        'recent_invoices': invoices.order_by('-issue_date', '-id')[:8],
        'recent_notifications': profile.notifications.select_related('student')[:5],
    }
    return render(request, 'parents/dashboard.html', context)


@login_required
def invoice_list(request):
    profile = _parent_profile(request.user)
    context = {**_portal_context(profile), 'invoices': _linked_invoices(profile)}
    return render(request, 'parents/invoice_list.html', context)


@login_required
def invoice_detail(request, pk):
    profile = _parent_profile(request.user)
    invoice = get_object_or_404(
        _linked_invoices(profile).prefetch_related('items__category'),
        pk=pk,
    )
    allocations = invoice.allocations.filter(payment__status=Payment.Status.CONFIRMED).select_related('payment')
    account = PaymentAccount.objects.filter(
        account_type=PaymentAccount.Type.HUBTEL,
        currency=settings.DEFAULT_CURRENCY,
        is_active=True,
    ).first()
    checkout_enabled = bool(account and settings.HUBTEL_API_ID and settings.HUBTEL_API_KEY and settings.HUBTEL_COLLECTION_ACCOUNT)
    return render(request, 'parents/invoice_detail.html', {
        **_portal_context(profile), 'invoice': invoice, 'allocations': allocations,
        'checkout_enabled': checkout_enabled,
    })


@login_required
@require_POST
def start_hubtel_payment(request, pk):
    profile = _parent_profile(request.user)
    invoice = get_object_or_404(_linked_invoices(profile), pk=pk)
    account = PaymentAccount.objects.filter(
        account_type=PaymentAccount.Type.HUBTEL,
        currency=settings.DEFAULT_CURRENCY,
        is_active=True,
    ).first()
    if not account or not (settings.HUBTEL_API_ID and settings.HUBTEL_API_KEY and settings.HUBTEL_COLLECTION_ACCOUNT):
        messages.error(request, 'Online payments are temporarily unavailable. Please contact the school office.')
        return redirect('parents:invoice_detail', pk=invoice.pk)
    try:
        payment = create_hubtel_payment(
            student=invoice.student,
            invoice_id=invoice.pk,
            account=account,
            user=request.user,
        )
        checkout_url = get_hubtel_checkout_url(
            payment=payment,
            email=request.user.email,
            callback_url=request.build_absolute_uri(reverse('payments:hubtel_callback')),
            return_url=request.build_absolute_uri(reverse('parents:hubtel_return')) + f'?reference={payment.reference}',
            cancellation_url=request.build_absolute_uri(reverse('parents:hubtel_return')) + f'?reference={payment.reference}',
        )
    except (IntegrityError, ValidationError, HubtelError) as error:
        messages.error(request, str(error))
        return redirect('parents:invoice_detail', pk=invoice.pk)
    return redirect(checkout_url)


@login_required
def payment_start(request):
    profile = _parent_profile(request.user)
    initial = {}
    requested_student = request.GET.get('student', '')
    if requested_student.isdigit() and profile.students.filter(pk=requested_student).exists():
        initial['student'] = requested_student
    form = ParentPaymentForm(request.POST or None, profile=profile, initial=initial or None)
    account = PaymentAccount.objects.filter(
        account_type=PaymentAccount.Type.HUBTEL,
        currency=settings.DEFAULT_CURRENCY,
        is_active=True,
    ).first()
    gateway_ready = bool(
        account and settings.HUBTEL_API_ID and settings.HUBTEL_API_KEY and settings.HUBTEL_COLLECTION_ACCOUNT
    )
    if request.method == 'POST' and form.is_valid():
        if not gateway_ready:
            form.add_error(None, 'Online payments are temporarily unavailable. Please contact the school office.')
        else:
            try:
                payment = create_hubtel_payment(
                    student=form.cleaned_data['student'],
                    account=account,
                    user=request.user,
                    amount=form.cleaned_data['amount'],
                )
                checkout_url = get_hubtel_checkout_url(
                    payment=payment,
                    email=request.user.email,
                    callback_url=request.build_absolute_uri(reverse('payments:hubtel_callback')),
                    return_url=request.build_absolute_uri(reverse('parents:hubtel_return')) + f'?reference={payment.reference}',
                    cancellation_url=request.build_absolute_uri(reverse('parents:hubtel_return')) + f'?reference={payment.reference}',
                )
            except (IntegrityError, ValidationError, HubtelError) as error:
                form.add_error(None, str(error))
            else:
                return redirect(checkout_url)
    return render(request, 'parents/payment_start.html', {
        **_portal_context(profile), 'form': form, 'gateway_ready': gateway_ready,
    })


@login_required
def hubtel_return(request):
    profile = _parent_profile(request.user)
    reference = request.GET.get('reference', '').strip()
    payment = Payment.objects.filter(
        reference=reference,
        method=Payment.Method.HUBTEL,
        student__parent_links__parent=profile,
    ).first() if reference else None
    result = 'unknown'
    detail = 'We could not match this checkout to a payment in your account.'
    if payment:
        result = 'pending'
        detail = 'Your payment is awaiting final confirmation from Hubtel.'
        try:
            status_data = get_transaction_status(reference)
            if (status_data.get('status') or status_data.get('Status')) == 'Paid':
                confirm_hubtel_payment(payment.pk, status_data)
                result = 'success'
                detail = 'Hubtel confirmed your payment.'
            elif (status_data.get('status') or status_data.get('Status')) == 'Unpaid':
                if payment.created_at <= timezone.now() - timedelta(minutes=5):
                    fail_hubtel_payment(payment.pk, 'Hubtel reports the transaction as unpaid after the checkout window.')
                    result = 'failed'
                    detail = 'Hubtel reports that this checkout was not paid. You can try again from the invoice page.'
                else:
                    detail = 'Hubtel has not confirmed payment yet. Your invoice balance remains reserved briefly while the payment is checked.'
        except (HubtelError, ValidationError):
            logger.exception('Could not verify parent Hubtel return %s.', reference)
    return render(request, 'parents/hubtel_result.html', {
        **_portal_context(profile), 'payment': payment, 'result': result, 'detail': detail,
    })


@login_required
def payment_history(request):
    profile = _parent_profile(request.user)
    payments = Payment.objects.filter(
        student__parent_links__parent=profile,
    ).select_related('student', 'account').prefetch_related('allocations__invoice').distinct()
    return render(request, 'parents/payment_history.html', {
        **_portal_context(profile), 'payments': payments,
    })


@login_required
def receipt(request, pk):
    profile = _parent_profile(request.user)
    payment = get_object_or_404(
        Payment.objects.select_related('student', 'account').prefetch_related('allocations__invoice'),
        pk=pk,
        status=Payment.Status.CONFIRMED,
        student__parent_links__parent=profile,
    )
    return render(request, 'parents/receipt.html', {**_portal_context(profile), 'payment': payment})


@login_required
def notification_list(request):
    profile = _parent_profile(request.user)
    notifications = profile.notifications.select_related('student', 'invoice', 'payment')
    return render(request, 'parents/notification_list.html', {
        **_portal_context(profile), 'notifications': notifications,
    })


@login_required
@require_POST
def notification_read(request, pk):
    profile = _parent_profile(request.user)
    notification = get_object_or_404(profile.notifications, pk=pk)
    if not notification.read_at:
        notification.read_at = timezone.now()
        notification.save(update_fields=['read_at'])
    return redirect(notification.target_url or 'parents:notifications')


@login_required
def profile(request):
    parent = _parent_profile(request.user)
    form = ParentProfileForm(request.POST or None, instance=parent, user=request.user)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            form.save()
        messages.success(request, 'Your contact information has been updated.')
        return redirect('parents:profile')
    return render(request, 'parents/profile.html', {**_portal_context(parent), 'form': form})
