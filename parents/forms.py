from django import forms

from students.models import Student
from .models import ParentProfile


class ParentProfileForm(forms.ModelForm):
    first_name = forms.CharField(max_length=150, widget=forms.TextInput(attrs={'class': 'form-control'}))
    last_name = forms.CharField(max_length=150, widget=forms.TextInput(attrs={'class': 'form-control'}))
    email = forms.EmailField(widget=forms.EmailInput(attrs={'class': 'form-control'}))

    class Meta:
        model = ParentProfile
        fields = ('phone',)
        widgets = {'phone': forms.TextInput(attrs={'class': 'form-control', 'autocomplete': 'tel'})}

    def __init__(self, *args, user, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)
        self.fields['first_name'].initial = user.first_name
        self.fields['last_name'].initial = user.last_name
        self.fields['email'].initial = user.email

    def save(self, commit=True):
        profile = super().save(commit=commit)
        self.user.first_name = self.cleaned_data['first_name']
        self.user.last_name = self.cleaned_data['last_name']
        self.user.email = self.cleaned_data['email']
        if commit:
            self.user.save(update_fields=['first_name', 'last_name', 'email'])
        return profile


class ParentPaymentForm(forms.Form):
    student = forms.ModelChoiceField(queryset=Student.objects.none(), label='Paying for')
    amount = forms.DecimalField(
        min_value=0.01,
        max_digits=12,
        decimal_places=2,
        label='Payment amount (GH₵)',
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0.01'}),
    )

    def __init__(self, *args, profile, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['student'].queryset = profile.students.order_by('last_name', 'first_name')
        self.fields['student'].widget.attrs['class'] = 'form-select'
