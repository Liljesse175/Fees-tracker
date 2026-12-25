from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.core.mail import send_mail
from django.urls import reverse
from django.utils import timezone

from fees.models import Invoice
from parents.models import ParentNotification, ParentProfile


class Command(BaseCommand):
    help = 'Create parent portal notices and email reminders for outstanding invoices due within seven days or overdue.'

    def handle(self, *args, **options):
        today = timezone.localdate()
        invoices = Invoice.objects.filter(
            status=Invoice.Status.ISSUED,
            due_date__lte=today + timedelta(days=7),
        ).select_related('student')
        created_count = 0
        for invoice in invoices:
            if invoice.balance_available <= 0:
                continue
            parents = ParentProfile.objects.filter(
                students=invoice.student,
                is_approved=True,
                user__is_active=True,
            ).select_related('user').distinct()
            overdue = invoice.due_date < today
            title = 'Overdue fee reminder' if overdue else 'Upcoming fee due date'
            timing = 'is overdue' if overdue else f'is due on {invoice.due_date:%d %b %Y}'
            message = (
                f'{invoice.invoice_number} for {invoice.student.full_name} {timing}. '
                f'Outstanding balance: GH₵ {invoice.balance_available:.2f}.'
            )
            for parent in parents:
                notice, created = ParentNotification.objects.get_or_create(
                    parent=parent,
                    dedupe_key=f'fee-reminder-{invoice.pk}',
                    defaults={
                        'student': invoice.student,
                        'invoice': invoice,
                        'title': title,
                        'message': message,
                        'target_url': reverse('parents:invoice_detail', args=[invoice.pk]),
                    },
                )
                if not created:
                    continue
                created_count += 1
                if parent.user.email:
                    send_mail(
                        subject=f'Global Virgins: {title.lower()} · {invoice.invoice_number}',
                        message=(
                            f'Hello {parent.user.get_full_name() or parent.user.get_username()},\n\n'
                            f'{message}\n\nSign in to the Global Virgins Parent Portal to review the invoice.'
                        ),
                        from_email=settings.DEFAULT_FROM_EMAIL,
                        recipient_list=[parent.user.email],
                        fail_silently=True,
                    )
        self.stdout.write(self.style.SUCCESS(f'Created {created_count} parent fee reminder(s).'))
