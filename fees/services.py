from django.core.exceptions import ValidationError
from django.db import transaction

from students.models import Student

from .models import FeeStructure, Invoice, InvoiceItem


@transaction.atomic
def generate_class_invoices(*, academic_year, term, class_or_grade, issue_date, due_date, include_optional=False):
    if term.academic_year_id != academic_year.pk:
        raise ValidationError('The selected term does not belong to the selected academic year.')
    if due_date < issue_date:
        raise ValidationError('The due date must be on or after the issue date.')

    structures = FeeStructure.objects.select_for_update().filter(
        academic_year=academic_year,
        term=term,
        class_or_grade=class_or_grade,
        is_active=True,
        category__is_active=True,
    ).select_related('category').order_by('category__name')
    if not include_optional:
        structures = structures.filter(is_mandatory=True)
    structures = list(structures)
    if not structures:
        raise ValidationError('No applicable fee structures were found for this class, year, and term.')

    students = list(Student.objects.select_for_update().filter(
        class_or_grade=class_or_grade,
        status=Student.Status.ACTIVE,
    ).order_by('pk'))
    if not students:
        raise ValidationError('There are no active students in the selected class or grade.')

    created = 0
    skipped = 0
    for student in students:
        existing_invoice = Invoice.objects.filter(
            student=student,
            term=term,
            status__in=(Invoice.Status.DRAFT, Invoice.Status.ISSUED),
        ).exists()
        if existing_invoice:
            skipped += 1
            continue

        invoice = Invoice.objects.create(
            student=student,
            academic_year=academic_year,
            term=term,
            issue_date=issue_date,
            due_date=due_date,
        )
        for structure in structures:
            InvoiceItem.objects.create(
                invoice=invoice,
                category=structure.category,
                kind=InvoiceItem.Kind.CHARGE,
                description=structure.category.name,
                quantity=1,
                unit_price=structure.amount,
            )
        invoice.issue()
        created += 1

    return {'created': created, 'skipped': skipped}
