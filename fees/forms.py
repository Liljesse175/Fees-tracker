from django import forms
from django.forms import inlineformset_factory

from core.models import AcademicYear, Term
from students.models import Student

from .models import FeeCategory, FeeStructure, Invoice, InvoiceItem


class InvoiceForm(forms.ModelForm):
    class Meta:
        model = Invoice
        fields = ('student', 'academic_year', 'term', 'issue_date', 'due_date', 'notes')
        widgets = {
            'issue_date': forms.DateInput(attrs={'type': 'date'}),
            'due_date': forms.DateInput(attrs={'type': 'date'}),
            'notes': forms.Textarea(attrs={'rows': 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['student'].queryset = Student.objects.filter(status=Student.Status.ACTIVE)
        for name, field in self.fields.items():
            field.widget.attrs['class'] = 'form-select' if name in ('student', 'academic_year', 'term') else 'form-control'

    def clean(self):
        cleaned = super().clean()
        year = cleaned.get('academic_year')
        term = cleaned.get('term')
        if year and term and term.academic_year_id != year.pk:
            self.add_error('term', 'Choose a term within the selected academic year.')
        issue_date = cleaned.get('issue_date')
        due_date = cleaned.get('due_date')
        if issue_date and due_date and due_date < issue_date:
            self.add_error('due_date', 'The due date must be on or after the issue date.')
        return cleaned


class InvoiceItemForm(forms.ModelForm):
    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.fields['category'].queryset = FeeCategory.objects.filter(is_active=True)
        self.fields['category'].required = False
        self.fields['unit_price'].widget.attrs.update({'inputmode': 'decimal', 'step': '0.01', 'min': '0.01'})
        self.fields['quantity'].widget.attrs.update({'min': '1', 'step': '1'})
        if user and user.has_perm('fees.apply_invoice_discount'):
            self.fields['kind'].widget.attrs['class'] = 'form-select'
        else:
            self.fields['kind'].choices = [
                (InvoiceItem.Kind.CHARGE, InvoiceItem.Kind.CHARGE.label),
            ]
            self.fields['kind'].widget.attrs['class'] = 'form-select'
        for name in ('category', 'description', 'quantity', 'unit_price'):
            self.fields[name].widget.attrs['class'] = 'form-control'

    class Meta:
        model = InvoiceItem
        fields = ('kind', 'category', 'description', 'quantity', 'unit_price')

    def clean(self):
        cleaned = super().clean()
        kind = cleaned.get('kind')
        category = cleaned.get('category')
        if kind == InvoiceItem.Kind.CHARGE and not category:
            self.add_error('category', 'Select a fee category for this charge.')
        if kind == InvoiceItem.Kind.DISCOUNT:
            if not self.user or not self.user.has_perm('fees.apply_invoice_discount'):
                self.add_error('kind', 'You do not have permission to apply invoice discounts.')
            if category:
                self.add_error('category', 'Discount lines should not have a fee category.')
        return cleaned


InvoiceItemFormSet = inlineformset_factory(
    Invoice,
    InvoiceItem,
    form=InvoiceItemForm,
    extra=1,
    min_num=1,
    validate_min=True,
    can_delete=True,
)


class BulkInvoiceForm(forms.Form):
    academic_year = forms.ModelChoiceField(queryset=AcademicYear.objects.all())
    term = forms.ModelChoiceField(queryset=Term.objects.select_related('academic_year').all())
    class_or_grade = forms.ChoiceField(choices=())
    issue_date = forms.DateField(widget=forms.DateInput(attrs={'type': 'date'}))
    due_date = forms.DateField(widget=forms.DateInput(attrs={'type': 'date'}))
    include_optional = forms.BooleanField(required=False, label='Include optional fee structures for the whole class')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        grades = Student.objects.filter(status=Student.Status.ACTIVE).values_list('class_or_grade', flat=True).distinct().order_by('class_or_grade')
        self.fields['class_or_grade'].choices = [('', 'Select a class or grade')] + [(grade, grade) for grade in grades]
        for name, field in self.fields.items():
            field.widget.attrs['class'] = 'form-check-input' if name == 'include_optional' else (
                'form-select' if name in ('academic_year', 'term', 'class_or_grade') else 'form-control'
            )

    def clean(self):
        cleaned = super().clean()
        year = cleaned.get('academic_year')
        term = cleaned.get('term')
        if year and term and term.academic_year_id != year.pk:
            self.add_error('term', 'Choose a term within the selected academic year.')
        issue_date = cleaned.get('issue_date')
        due_date = cleaned.get('due_date')
        if issue_date and due_date and due_date < issue_date:
            self.add_error('due_date', 'The due date must be on or after the issue date.')
        return cleaned
