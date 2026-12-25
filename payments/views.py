from decimal import Decimal, InvalidOperation
import json
import logging
from datetime import timedelta

from django.contrib import messages
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError
from django.db.models import Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.views.decorators.csrf import csrf_exempt

from accounts.decorators import staff_permission_required
from fees.models import Invoice
from students.models import Student
from .forms import PaymentAllocationFormSet, PaymentEntryForm, PaymentReversalForm, HubtelCheckoutForm
from .gateways.hubtel import HubtelError, get_transaction_status
from .models import Payment, reverse_payment
from .services import (
    confirm_hubtel_payment,
    create_hubtel_payment,
    fail_hubtel_payment,
    get_hubtel_checkout_url,
    record_manual_payment,
)


logger = logging.getLogger(__name__)


@staff_permission_required('payments.view_payment')
def payment_list(request):
    payments = Payment.objects.select_related('student', 'account', 'recorded_by').prefetch_related('allocations__invoice')
    query = request.GET.get('q', '').strip()
    status = request.GET.get('status', '').strip()
    if query:
        payments = payments.filter(
            Q(reference__icontains=query)
            | Q(student__student_id__icontains=query)
            | Q(student__first_name__icontains=query)
            | Q(student__last_name__icontains=query)
        )
    if status in Payment.Status.values:
        payments = payments.filter(status=status)
    page = Paginator(payments, 25).get_page(request.GET.get('page'))
    return render(request, 'payments/payment_list.html', {
        'payments': page.object_list,
        'page': page,
        'query': query,
        'status_filter': status,
        'statuses': Payment.Status.choices,
        'hubtel_enabled': bool(settings.HUBTEL_API_ID and settings.HUBTEL_API_KEY and settings.HUBTEL_COLLECTION_ACCOUNT),
    })


@staff_permission_required('payments.view_payment')
def payment_detail(request, pk):
    payment = get_object_or_404(
        Payment.objects.select_related('student', 'account', 'recorded_by').prefetch_related('allocations__invoice'),
        pk=pk,
    )
    reversal_form = PaymentReversalForm()
    return render(request, 'payments/payment_detail.html', {
        'payment': payment,
        'reversal': getattr(payment, 'reversal', None),
        'reversal_form': reversal_form,
    })


@staff_permission_required('payments.add_payment')
def payment_create(request):
    initial = {'student': request.GET.get('student')} if request.method == 'GET' and request.GET.get('student', '').isdigit() else None
    form = PaymentEntryForm(request.POST or None, initial=initial)
    student_id = request.GET.get('student', '') if request.method == 'GET' else ''
    if form.is_bound and form.is_valid():
        student_id = str(form.cleaned_data['student'].pk)
    elif form.is_bound:
        student_id = request.POST.get('student', '')

    invoice_queryset = Invoice.objects.none()
    if student_id.isdigit():
        invoice_queryset = Invoice.objects.filter(
            student_id=student_id,
            status=Invoice.Status.ISSUED,
        ).select_related('student').order_by('due_date', 'invoice_number')

    amount = Decimal('0.00')
    if form.is_bound:
        if form.is_valid():
            amount = form.cleaned_data['amount']
        else:
            try:
                amount = Decimal(request.POST.get('amount', '0'))
            except (InvalidOperation, TypeError):
                pass
    allocation_formset = PaymentAllocationFormSet(
        request.POST if request.method == 'POST' else None,
        prefix='allocations',
        payment_amount=amount,
    )
    for allocation_form in allocation_formset.forms:
        allocation_form.fields['invoice'].queryset = invoice_queryset

    if request.method == 'POST' and form.is_valid() and allocation_formset.is_valid():
        try:
            payment = record_manual_payment(
                cleaned_data=form.cleaned_data,
                allocations=[row for row in allocation_formset.cleaned_data if row.get('invoice')],
                user=request.user,
            )
        except (IntegrityError, ValidationError) as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, f'Payment {payment.reference} was recorded.')
            return redirect('payments:detail', pk=payment.pk)

    return render(request, 'payments/payment_form.html', {
        'form': form,
        'allocation_formset': allocation_formset,
        'heading': 'Record payment',
    })


@staff_permission_required('payments.add_payment')
def invoice_options(request):
    student_id = request.GET.get('student', '')
    if not student_id.isdigit():
        return JsonResponse({'invoices': []})
    invoices = Invoice.objects.filter(
        student_id=student_id,
        status=Invoice.Status.ISSUED,
    ).order_by('due_date', 'invoice_number')
    return JsonResponse({'invoices': [
        {
            'id': invoice.pk,
            'label': f'{invoice.invoice_number} · available GH₵ {invoice.balance_available:.2f}',
        }
        for invoice in invoices
        if invoice.balance_available > Decimal('0.00')
    ]})


@staff_permission_required('payments.add_payment')
def hubtel_start(request):
    initial = {}
    if request.method == 'GET':
        student_id = request.GET.get('student', '')
        if student_id.isdigit():
            initial['student'] = student_id
            student = Student.objects.filter(pk=student_id).first()
            if student:
                initial['email'] = student.email or student.guardian_email
    form = HubtelCheckoutForm(request.POST or None, initial=initial or None)
    form_is_valid = form.is_valid() if request.method == 'POST' else False
    configuration_errors = []
    student_id = request.POST.get('student', '') if request.method == 'POST' else request.GET.get('student', '')
    candidate_invoices = Invoice.objects.filter(
        student_id=student_id,
        status=Invoice.Status.ISSUED,
    ).order_by('due_date', 'invoice_number') if student_id.isdigit() else Invoice.objects.none()
    available_ids = [invoice.pk for invoice in candidate_invoices if invoice.balance_available > 0]
    form.fields['invoice'].queryset = Invoice.objects.filter(pk__in=available_ids).order_by('due_date', 'invoice_number')

    if request.method == 'POST':
        if not (settings.HUBTEL_API_ID and settings.HUBTEL_API_KEY and settings.HUBTEL_COLLECTION_ACCOUNT):
            form.add_error(None, 'Hubtel is not configured. Set its API ID, API key, and collection account first.')
        elif form_is_valid:
            try:
                payment = create_hubtel_payment(
                    student=form.cleaned_data['student'],
                    invoice_id=form.cleaned_data['invoice'].pk,
                    account=form.cleaned_data['account'],
                    user=request.user,
                )
                checkout_url = get_hubtel_checkout_url(
                    payment=payment,
                    email=form.cleaned_data['email'],
                    callback_url=request.build_absolute_uri(reverse('payments:hubtel_callback')),
                    return_url=request.build_absolute_uri(reverse('payments:hubtel_return')) + f'?reference={payment.reference}',
                    cancellation_url=request.build_absolute_uri(reverse('payments:hubtel_return')) + f'?reference={payment.reference}',
                )
            except (IntegrityError, ValidationError, HubtelError) as error:
                form.add_error(None, str(error))
            else:
                return redirect(checkout_url)
    elif not (settings.HUBTEL_API_ID and settings.HUBTEL_API_KEY and settings.HUBTEL_COLLECTION_ACCOUNT):
        configuration_errors.append('Hubtel is not configured. Set its API ID, API key, and collection account first.')
    has_hubtel_account = form.fields['account'].queryset.exists()
    if not has_hubtel_account:
        message = 'Add an active GHS Hubtel account in Administration before starting checkout.'
        if request.method == 'POST':
            form.add_error('account', message)
        else:
            configuration_errors.append(message)

    return render(request, 'payments/hubtel_start.html', {
        'form': form,
        'has_hubtel_account': has_hubtel_account,
        'hubtel_configured': bool(settings.HUBTEL_API_ID and settings.HUBTEL_API_KEY and settings.HUBTEL_COLLECTION_ACCOUNT),
        'configuration_errors': configuration_errors,
    })


def hubtel_return(request):
    reference = request.GET.get('reference', '').strip()
    result = 'unknown'
    detail = 'We could not match this checkout to a payment record. Please contact the school office.'
    if reference:
        payment = Payment.objects.filter(reference=reference, method=Payment.Method.HUBTEL).first()
        if payment:
            try:
                transaction_data = get_transaction_status(reference)
                status = transaction_data.get('status') or transaction_data.get('Status')
                if status == 'Paid':
                    confirm_hubtel_payment(payment.pk, transaction_data)
                    result = 'success'
                    detail = 'Hubtel verified your payment. You may close this page.'
                elif status in {'Unpaid', 'Refunded'}:
                    if status == 'Refunded':
                        result = 'pending'
                        detail = 'Hubtel reports a refund. The school will review the payment record.'
                    else:
                        result = 'pending'
                        detail = 'Hubtel has not confirmed payment yet. The payment remains pending while the school checks it.'
                else:
                    result = 'pending'
                    detail = 'The payment is still being confirmed. The school will update the record when Hubtel reports the final result.'
            except HubtelError:
                logger.exception('Hubtel return verification request failed for reference %s.', reference)
                result = 'pending'
                detail = 'We could not verify this payment just now. It remains pending and can be reconciled by the school.'
            except ValidationError:
                logger.exception('Hubtel return data did not match payment reference %s.', reference)
                result = 'pending'
                detail = 'This payment could not be verified automatically. It remains pending for the school to review.'
    return render(request, 'payments/hubtel_result.html', {
        'result': result,
        'detail': detail,
        'reference': reference,
    })


@csrf_exempt
@require_POST
def hubtel_callback(request):
    try:
        event = json.loads(request.body.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return HttpResponse(status=400)
    if not isinstance(event, dict):
        return HttpResponse(status=400)
    event_data = event.get('Data') or event.get('data') or event
    if not isinstance(event_data, dict):
        return HttpResponse(status=200)
    reference = event_data.get('ClientReference') or event_data.get('clientReference') or event_data.get('client_reference', '')
    if not reference:
        return HttpResponse(status=200)
    payment = Payment.objects.filter(reference=reference, method=Payment.Method.HUBTEL).first()
    if not payment:
        return HttpResponse(status=200)
    try:
        transaction_data = get_transaction_status(reference)
        if (transaction_data.get('status') or transaction_data.get('Status')) == 'Paid':
            confirm_hubtel_payment(payment.pk, transaction_data)
        else:
            logger.warning(
                'Hubtel callback is not yet verifiable for reference %s.',
                reference,
            )
            return HttpResponse(status=503)
    except HubtelError:
        logger.exception('Hubtel callback verification failed for reference %s.', reference)
        return HttpResponse(status=503)
    except ValidationError:
        logger.exception('Hubtel callback data did not match payment reference %s.', reference)
    return HttpResponse(status=200)


@staff_permission_required('payments.change_payment')
@require_POST
def hubtel_reconcile(request, pk):
    payment = get_object_or_404(Payment, pk=pk, method=Payment.Method.HUBTEL)
    if payment.status != Payment.Status.PENDING:
        messages.info(request, 'Only pending Hubtel payments can be checked.')
        return redirect('payments:detail', pk=payment.pk)
    try:
        transaction_data = get_transaction_status(payment.reference)
        status = transaction_data.get('status') or transaction_data.get('Status')
        if status == 'Paid':
            confirm_hubtel_payment(payment.pk, transaction_data)
            messages.success(request, 'Hubtel verified the payment successfully.')
        elif status == 'Unpaid' and payment.created_at <= timezone.now() - timedelta(minutes=5):
            fail_hubtel_payment(payment.pk, 'Hubtel reports the transaction as unpaid after the checkout window.')
            messages.warning(request, 'Hubtel reports this transaction as unpaid; the invoice balance is available again.')
        else:
            messages.info(request, f'Hubtel reports transaction status: {status or "pending"}.')
    except (HubtelError, ValidationError) as error:
        messages.error(request, str(error))
    return redirect('payments:detail', pk=payment.pk)


@staff_permission_required('payments.reverse_payment')
@require_POST
def payment_reverse(request, pk):
    payment = get_object_or_404(Payment, pk=pk)
    form = PaymentReversalForm(request.POST)
    if form.is_valid():
        try:
            reverse_payment(payment.pk, request.user, form.cleaned_data['reason'])
        except ValidationError as error:
            messages.error(request, str(error))
        else:
            messages.success(request, f'Payment {payment.reference} was reversed and the action was recorded.')
    else:
        messages.error(request, 'Enter a reason to reverse this payment.')
    return redirect('payments:detail', pk=payment.pk)
