from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Case, DecimalField, ExpressionWrapper, F, Sum, Value, When
from django.db.models.functions import Coalesce
from django.shortcuts import render

from core.models import AcademicYear
from fees.models import Invoice, InvoiceItem
from payments.models import Payment, PaymentAllocation

from .forms import FinancialReportFilterForm


ZERO = Value(Decimal('0.00'), output_field=DecimalField(max_digits=16, decimal_places=2))
MONEY = DecimalField(max_digits=16, decimal_places=2)


@login_required
def financial_report(request):
    if not request.user.is_staff or not (
        request.user.is_superuser
        or (request.user.has_perm('fees.view_invoice')
            and request.user.has_perm('payments.view_payment'))
    ):
        raise PermissionDenied

    form = FinancialReportFilterForm(request.GET or None)
    invoices = Invoice.objects.filter(status=Invoice.Status.ISSUED)
    payments = Payment.objects.filter(status=Payment.Status.CONFIRMED)
    if form.is_valid():
        academic_year = form.cleaned_data['academic_year']
        term = form.cleaned_data['term']
        start_date = form.cleaned_data['start_date']
        end_date = form.cleaned_data['end_date']
        if academic_year:
            invoices = invoices.filter(academic_year=academic_year)
            payments = payments.filter(received_at__date__gte=academic_year.starts_on,
                                       received_at__date__lte=academic_year.ends_on)
        if term:
            invoices = invoices.filter(term=term)
            payments = payments.filter(received_at__date__gte=term.starts_on,
                                       received_at__date__lte=term.ends_on)
        if start_date:
            payments = payments.filter(received_at__date__gte=start_date)
        if end_date:
            payments = payments.filter(received_at__date__lte=end_date)

    invoice_ids = invoices.values_list('pk', flat=True)
    line_total = ExpressionWrapper(F('quantity') * F('unit_price'), output_field=MONEY)
    signed_total = Case(
        When(kind=InvoiceItem.Kind.DISCOUNT,
             then=ExpressionWrapper(line_total * Value(-1), output_field=MONEY)),
        default=line_total,
        output_field=MONEY,
    )
    invoice_totals = dict(InvoiceItem.objects.filter(invoice_id__in=invoice_ids)
                          .values('invoice_id').annotate(total=Sum(signed_total))
                          .values_list('invoice_id', 'total'))
    paid_totals = dict(PaymentAllocation.objects.filter(
        invoice_id__in=invoice_ids, payment__status=Payment.Status.CONFIRMED,
    ).values('invoice_id').annotate(total=Sum('amount'))
      .values_list('invoice_id', 'total'))
    total_invoiced = sum(invoice_totals.values(), Decimal('0.00'))
    total_outstanding = sum(
        (max(Decimal('0.00'), total - paid_totals.get(invoice_id, Decimal('0.00')))
         for invoice_id, total in invoice_totals.items()),
        Decimal('0.00'),
    )

    collected = payments.aggregate(total=Coalesce(Sum('amount'), ZERO))['total']
    method_totals = list(payments.values('method').annotate(total=Sum('amount')).order_by('-total'))
    method_labels = dict(Payment.Method.choices)
    for row in method_totals:
        row['label'] = method_labels.get(row['method'], row['method'])
    recent_payments = payments.select_related('student').order_by('-received_at', '-pk')[:12]

    return render(request, 'reports/financial_report.html', {
        'form': form,
        'total_invoiced': total_invoiced,
        'total_outstanding': total_outstanding,
        'total_collected': collected,
        'method_totals': method_totals,
        'recent_payments': recent_payments,
        'issued_invoice_count': invoices.count(),
        'confirmed_payment_count': payments.count(),
    })
