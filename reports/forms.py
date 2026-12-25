from django import forms

from core.models import AcademicYear, Term


class FinancialReportFilterForm(forms.Form):
    academic_year = forms.ModelChoiceField(
        queryset=AcademicYear.objects.all(), required=False, empty_label='All academic years',
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    term = forms.ModelChoiceField(
        queryset=Term.objects.select_related('academic_year').all(), required=False,
        empty_label='All terms', widget=forms.Select(attrs={'class': 'form-select'}),
    )
    start_date = forms.DateField(
        required=False, widget=forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
    )
    end_date = forms.DateField(
        required=False, widget=forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
    )

    def clean(self):
        cleaned_data = super().clean()
        year = cleaned_data.get('academic_year')
        term = cleaned_data.get('term')
        start_date = cleaned_data.get('start_date')
        end_date = cleaned_data.get('end_date')
        if year and term and term.academic_year_id != year.pk:
            self.add_error('term', 'Choose a term within the selected academic year.')
        if start_date and end_date and end_date < start_date:
            self.add_error('end_date', 'End date must be on or after the start date.')
        return cleaned_data
