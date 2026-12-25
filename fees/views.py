from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.decorators import staff_permission_required
from core.models import AcademicYear, Term
from payments.models import Payment
from students.models import Student

from .forms import BulkInvoiceForm, InvoiceForm, InvoiceItemFormSet
from .models import FeeStructure, Invoice, InvoiceItem
from .services import generate_class_invoices


@staff_permission_required('fees.view_invoice')
def invoice_list(request):
    invoices = Invoice.objects.select_related('student', 'academic_year', 'term').all()
    query = request.GET.get('q', '').strip()
    year_id = request.GET.get('academic_year', '').strip()
    term_id = request.GET.get('term', '').strip()
    status = request.GET.get('status', '').strip()

    if query:
        invoices = invoices.filter(
            Q(invoice_number__icontains=query)
            | Q(student__student_id__icontains=query)
            | Q(student__first_name__icontains=query)
            | Q(student__last_name__icontains=query)
            | Q(student__other_names__icontains=query)
        )
    if year_id.isdigit():
        invoices = invoices.filter(academic_year_id=year_id)
    if term_id.isdigit():
        invoices = invoices.filter(term_id=term_id)
    if status in Invoice.Status.values:
        invoices = invoices.filter(status=status)

    page = Paginator(invoices, 25).get_page(request.GET.get('page'))
    return render(request, 'fees/invoice_list.html', {
        'page': page,
        'invoices': page.object_list,
        'query': query,
        'year_filter': year_id,
        'term_filter': term_id,
        'status_filter': status,
        'years': AcademicYear.objects.all(),
        'terms': Term.objects.select_related('academic_year').all(),
        'statuses': Invoice.Status.choices,
    })


@staff_permission_required('fees.view_invoice')
def invoice_detail(request, pk):
    invoice = get_object_or_404(
        Invoice.objects.select_related('student', 'academic_year', 'term').prefetch_related('items__category'),
        pk=pk,
    )
    allocations = invoice.allocations.select_related('payment', 'payment__account').order_by('-allocated_at')
    return render(request, 'fees/invoice_detail.html', {
        'invoice': invoice,
        'allocations': allocations,
        'print_mode': False,
    })


@staff_permission_required('fees.view_invoice')
def invoice_print(request, pk):
    invoice = get_object_or_404(
        Invoice.objects.select_related('student', 'academic_year', 'term').prefetch_related('items__category'),
        pk=pk,
    )
    return render(request, 'fees/invoice_detail.html', {
        'invoice': invoice,
        'allocations': invoice.allocations.select_related('payment', 'payment__account'),
        'print_mode': True,
    })


@staff_permission_required('fees.add_invoice')
def invoice_create(request):
    if not request.user.has_perm('fees.add_invoiceitem'):
        raise PermissionDenied
    invoice = Invoice()
    form_data = request.POST if request.method == 'POST' else None
    form = InvoiceForm(form_data)
    formset = InvoiceItemFormSet(
        form_data,
        instance=invoice,
        prefix='items',
        form_kwargs={'user': request.user},
    )

    if request.method == 'POST' and form.is_valid() and formset.is_valid():
        try:
            with transaction.atomic():
                invoice = form.save(commit=False)
                invoice.status = Invoice.Status.DRAFT
                invoice.save()
                formset.instance = invoice
                formset.save()
                invoice.issue()
        except (IntegrityError, ValidationError) as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, f'Invoice {invoice.invoice_number} was issued.')
            return redirect('fees:invoice_detail', pk=invoice.pk)

    return render(request, 'fees/invoice_form.html', {
        'form': form,
        'formset': formset,
        'heading': 'Create invoice',
        'invoice': None,
    })


@staff_permission_required('fees.add_invoice')
def invoice_bulk_create(request):
    if not request.user.has_perm('fees.add_invoiceitem'):
        raise PermissionDenied
    form_data = request.POST if request.method == 'POST' else None
    form = BulkInvoiceForm(form_data)
    if request.method == 'POST' and form.is_valid():
        try:
            result = generate_class_invoices(**form.cleaned_data)
        except ValidationError as error:
            form.add_error(None, str(error))
        else:
            messages.success(
                request,
                f"Created {result['created']} invoices; skipped {result['skipped']} students who already have an active invoice for this term.",
            )
            return redirect('fees:invoice_list')
    return render(request, 'fees/invoice_bulk_form.html', {'form': form})


@staff_permission_required('fees.cancel_invoice')
@require_POST
def invoice_cancel(request, pk):
    invoice = get_object_or_404(Invoice, pk=pk)
    try:
        invoice.cancel()
    except ValidationError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f'Invoice {invoice.invoice_number} was cancelled.')
    return redirect('fees:invoice_detail', pk=invoice.pk)


@staff_permission_required('fees.view_feestructure')
def fee_structure_lookup(request):
    try:
        student_id = int(request.GET.get('student', ''))
        year_id = int(request.GET.get('academic_year', ''))
        term_id = int(request.GET.get('term', ''))
    except (TypeError, ValueError):
        return JsonResponse({'error': 'Select a student, academic year, and term first.'}, status=400)

    student = get_object_or_404(Student, pk=student_id, status=Student.Status.ACTIVE)
    year = get_object_or_404(AcademicYear, pk=year_id)
    term = get_object_or_404(Term, pk=term_id)
    if term.academic_year_id != year.pk:
        return JsonResponse({'error': 'The selected term does not belong to the selected academic year.'}, status=400)

    structures = FeeStructure.objects.filter(
        academic_year=year,
        term=term,
        class_or_grade=student.class_or_grade,
        is_active=True,
        category__is_active=True,
    ).select_related('category').order_by('category__name')
    return JsonResponse({
        'structures': [
            {
                'category_id': structure.category_id,
                'category_name': structure.category.name,
                'description': structure.category.name,
                'quantity': 1,
                'unit_price': str(structure.amount),
            }
            for structure in structures
        ],
    })
