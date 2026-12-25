from decimal import Decimal

from django import forms
from django.conf import settings
from django.core.exceptions import ValidationError
from django.forms import BaseFormSet, formset_factory
from django.utils import timezone

from fees.models import Invoice
from students.models import Student
from .models import Payment, PaymentAccount


class InvoiceBalanceChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, invoice):
        return f'{invoice.invoice_number} · available GH₵ {invoice.balance_available:.2f}'


class PaymentEntryForm(forms.ModelForm):
    class Meta:
        model = Payment
        fields = ('student', 'account', 'method', 'amount', 'received_at', 'reference', 'notes')
        widgets = {
            'received_at': forms.DateTimeInput(attrs={'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M'),
            'notes': forms.Textarea(attrs={'rows': 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['account'].queryset = PaymentAccount.objects.filter(
            is_active=True,
            currency=settings.DEFAULT_CURRENCY,
        ).exclude(account_type__in=(PaymentAccount.Type.PAYSTACK, PaymentAccount.Type.HUBTEL))
        self.fields['method'].choices = [
            choice for choice in Payment.Method.choices
            if choice[0] not in (Payment.Method.PAYSTACK, Payment.Method.HUBTEL)
        ]
        self.fields['received_at'].input_formats = ['%Y-%m-%dT%H:%M', '%Y-%m-%d %H:%M:%S']
        self.fields['student'].queryset = self.fields['student'].queryset.order_by('last_name', 'first_name')
        for field in self.fields.values():
            field.widget.attrs['class'] = 'form-select' if isinstance(field.widget, forms.Select) else 'form-control'

    def clean(self):
        data = super().clean()
        account = data.get('account')
        method = data.get('method')
        received_at = data.get('received_at')
        expected_account_types = {
            Payment.Method.CASH: PaymentAccount.Type.CASH,
            Payment.Method.MOBILE_MONEY: PaymentAccount.Type.MOBILE_MONEY,
            Payment.Method.BANK_TRANSFER: PaymentAccount.Type.BANK,
        }
        if account and account.account_type != PaymentAccount.Type.OTHER:
            expected_type = expected_account_types.get(method)
            if expected_type and account.account_type != expected_type:
                self.add_error('account', 'Choose an account that matches the payment method.')
            elif method == Payment.Method.OTHER:
                self.add_error('method', 'Choose a payment method that matches this account.')
        if received_at and received_at > timezone.now():
            self.add_error('received_at', 'The received date cannot be in the future.')
        return data


class PaymentAllocationForm(forms.Form):
    invoice = InvoiceBalanceChoiceField(queryset=Invoice.objects.none(), required=False)
    amount = forms.DecimalField(min_value=Decimal('0.01'), max_digits=12, decimal_places=2, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['invoice'].widget.attrs['class'] = 'form-select'
        self.fields['amount'].widget.attrs.update({'class': 'form-control', 'step': '0.01'})

    def clean(self):
        data = super().clean()
        if bool(data.get('invoice')) != bool(data.get('amount')):
            raise ValidationError('Choose an invoice and enter an amount, or leave both blank.')
        return data


class BasePaymentAllocationFormSet(BaseFormSet):
    def __init__(self, *args, payment_amount=Decimal('0.00'), **kwargs):
        self.payment_amount = payment_amount
        super().__init__(*args, **kwargs)

    def clean(self):
        super().clean()
        if any(self.errors):
            return
        rows = [form.cleaned_data for form in self.forms if form.cleaned_data.get('invoice')]
        invoices = [row['invoice'].pk for row in rows]
        if len(invoices) != len(set(invoices)):
            raise ValidationError('Each invoice can only appear once.')
        total = sum((row['amount'] for row in rows), Decimal('0.00'))
        if total > self.payment_amount:
            raise ValidationError('The allocation total cannot exceed the payment amount.')
        for row in rows:
            if row['amount'] > row['invoice'].balance_available:
                raise ValidationError(f"Allocation to {row['invoice'].invoice_number} exceeds its balance due.")


PaymentAllocationFormSet = formset_factory(
    PaymentAllocationForm,
    formset=BasePaymentAllocationFormSet,
    extra=3,
    max_num=10,
    validate_max=True,
)


class PaymentReversalForm(forms.Form):
    reason = forms.CharField(widget=forms.Textarea(attrs={'rows': 4}), max_length=2000)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['reason'].widget.attrs['class'] = 'form-control'


class HubtelCheckoutForm(forms.Form):
    student = forms.ModelChoiceField(queryset=Student.objects.none())
    invoice = InvoiceBalanceChoiceField(queryset=Invoice.objects.none())
    account = forms.ModelChoiceField(queryset=PaymentAccount.objects.none(), label='Hubtel account')
    email = forms.EmailField(label='Payer email')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['student'].queryset = Student.objects.order_by('last_name', 'first_name')
        self.fields['account'].queryset = PaymentAccount.objects.filter(
            account_type=PaymentAccount.Type.HUBTEL,
            currency=settings.DEFAULT_CURRENCY,
            is_active=True,
        )
        for field in self.fields.values():
            field.widget.attrs['class'] = 'form-select' if isinstance(field.widget, forms.Select) else 'form-control'
