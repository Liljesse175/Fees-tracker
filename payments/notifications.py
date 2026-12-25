import logging

from django.conf import settings
from django.core.mail import send_mail
from django.urls import reverse

from parents.models import ParentNotification, ParentProfile
from .models import Payment, StudentCreditTransaction


logger = logging.getLogger(__name__)


def notify_payment_confirmed(payment_id):
    payment = Payment.objects.select_related('student').get(pk=payment_id)
    parents = ParentProfile.objects.filter(
        students=payment.student,
        is_approved=True,
        user__is_active=True,
    ).select_related('user').distinct()
    for parent in parents:
        credit_amount = payment.student_credit_amount
        credit_text = f' GH₵ {credit_amount:.2f} was also stored as fee credit for future invoices.' if credit_amount else ''
        notification, created = ParentNotification.objects.get_or_create(
            parent=parent,
            dedupe_key=f'payment-confirmed-{payment.pk}',
            defaults={
                'student': payment.student,
                'payment': payment,
                'title': 'Payment confirmed',
                'message': f'A payment of GH₵ {payment.amount:.2f} for {payment.student.full_name} has been confirmed.{credit_text}',
                'target_url': reverse('parents:receipt', args=[payment.pk]),
            },
        )
        if created and parent.user.email:
            try:
                send_mail(
                    subject=f'Global Virgins: payment confirmed ({payment.reference})',
                    message=(
                        f'Hello {parent.user.get_full_name() or parent.user.get_username()},\n\n'
                        f'A payment of GH₵ {payment.amount:.2f} for {payment.student.full_name} '
                        f'has been confirmed. Reference: {payment.reference}.{credit_text}\n'
                        f'Sign in to your Global Virgins Parent Portal to view the receipt.'
                    ),
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    recipient_list=[parent.user.email],
                    fail_silently=True,
                )
            except Exception:
                logger.exception('Could not send payment confirmation email for payment %s.', payment.pk)
    return parents.count()


def notify_credit_applied(credit_id, invoice_id, amount):
    credit = StudentCreditTransaction.objects.select_related('student', 'payment').get(pk=credit_id)
    invoice = credit.student.invoices.get(pk=invoice_id)
    parents = ParentProfile.objects.filter(
        students=credit.student,
        is_approved=True,
        user__is_active=True,
    ).select_related('user').distinct()
    for parent in parents:
        notice, created = ParentNotification.objects.get_or_create(
            parent=parent,
            dedupe_key=f'credit-applied-{credit.pk}-{invoice.pk}',
            defaults={
                'student': credit.student,
                'invoice': invoice,
                'payment': credit.payment,
                'title': 'Fee credit applied',
                'message': f'GH₵ {amount:.2f} of {credit.student.full_name}’s available fee credit was applied to {invoice.invoice_number}.',
                'target_url': reverse('parents:invoice_detail', args=[invoice.pk]),
            },
        )
        if created and parent.user.email:
            send_mail(
                subject=f'Global Virgins: fee credit applied · {invoice.invoice_number}',
                message=(
                    f'Hello {parent.user.get_full_name() or parent.user.get_username()},\n\n'
                    f'GH₵ {amount:.2f} of {credit.student.full_name}’s fee credit was applied to '
                    f'{invoice.invoice_number}. Sign in to review the updated balance.'
                ),
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[parent.user.email],
                fail_silently=True,
            )
    return parents.count()
