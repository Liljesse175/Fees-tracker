from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Case, DecimalField, ExpressionWrapper, F, Q, Sum, Value, When
from django.db.models.functions import Coalesce
from django.shortcuts import redirect, render

from fees.models import Invoice, InvoiceItem
from payments.models import Payment, PaymentAllocation
from students.models import Student


@login_required
def dashboard(request):
    if not request.user.is_staff:
        profile = getattr(request.user, 'parent_profile', None)
        if profile and profile.is_approved:
            return redirect('parents:dashboard')
        raise PermissionDenied
    if not request.user.is_superuser and not request.user.has_perm('students.view_student'):
        raise PermissionDenied

    paid_total = Payment.objects.filter(status=Payment.Status.CONFIRMED).aggregate(
        total=Coalesce(Sum('amount'), Value(Decimal('0.00')), output_field=DecimalField(max_digits=14, decimal_places=2)),
    )['total']
    issued_invoice_ids = list(Invoice.objects.filter(status=Invoice.Status.ISSUED).values_list('id', flat=True))
    line_amount = ExpressionWrapper(
        F('quantity') * F('unit_price'),
        output_field=DecimalField(max_digits=16, decimal_places=2),
    )
    signed_line_amount = Case(
        When(
            kind=InvoiceItem.Kind.DISCOUNT,
            then=ExpressionWrapper(line_amount * Value(-1), output_field=DecimalField(max_digits=16, decimal_places=2)),
        ),
        default=line_amount,
        output_field=DecimalField(max_digits=16, decimal_places=2),
    )
    invoice_totals = dict(InvoiceItem.objects.filter(
        invoice_id__in=issued_invoice_ids,
    ).values('invoice_id').annotate(total=Sum(signed_line_amount)).values_list('invoice_id', 'total'))
    paid_totals = dict(PaymentAllocation.objects.filter(
        invoice_id__in=issued_invoice_ids,
        payment__status=Payment.Status.CONFIRMED,
    ).values('invoice_id').annotate(total=Sum('amount')).values_list('invoice_id', 'total'))
    total_invoiced = sum(invoice_totals.values(), Decimal('0.00'))
    outstanding_total = sum(
        (max(Decimal('0.00'), total - paid_totals.get(invoice_id, Decimal('0.00')))
         for invoice_id, total in invoice_totals.items()),
        Decimal('0.00'),
    )
    context = {
        'active_student_count': Student.objects.filter(status=Student.Status.ACTIVE).count(),
        'total_students': Student.objects.count(),
        'total_collected': paid_total,
        'total_invoiced': total_invoiced,
        'outstanding_total': outstanding_total,
        'recent_students': Student.objects.order_by('-created_at')[:6],
    }
    return render(request, 'core/dashboard.html', context)
