from django import forms

from .models import Student


class StudentForm(forms.ModelForm):
    class Meta:
        model = Student
        fields = (
            'student_id', 'first_name', 'last_name', 'other_names', 'gender',
            'date_of_birth', 'class_or_grade', 'email', 'phone', 'guardian_name',
            'guardian_phone', 'guardian_email', 'address', 'enrollment_date', 'status',
        )
        widgets = {
            'date_of_birth': forms.DateInput(attrs={'type': 'date'}),
            'enrollment_date': forms.DateInput(attrs={'type': 'date'}),
            'address': forms.Textarea(attrs={'rows': 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs['class'] = f"{field.widget.attrs.get('class', '')} form-control".strip()
        for name in ('gender', 'status'):
            self.fields[name].widget.attrs['class'] = 'form-select'
        self.fields['date_of_birth'].required = False
        self.fields['email'].required = False
        self.fields['phone'].required = False
        self.fields['guardian_name'].required = False
        self.fields['guardian_phone'].required = False
        self.fields['guardian_email'].required = False
        self.fields['address'].required = False
