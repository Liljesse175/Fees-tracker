from decimal import Decimal

import django.core.validators
import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models


def migrate_legacy_invoice_values(apps, schema_editor):
    Invoice = apps.get_model('fees', 'Invoice')
    InvoiceItem = apps.get_model('fees', 'InvoiceItem')
    database = schema_editor.connection.alias

    for invoice in Invoice.objects.using(database).select_related('term', 'category').iterator():
        created_at = invoice.created_at
        if django.utils.timezone.is_aware(created_at):
            issue_date = django.utils.timezone.localtime(created_at).date()
        else:
            issue_date = created_at.date()

        InvoiceItem.objects.using(database).create(
            invoice_id=invoice.pk,
            category_id=invoice.category_id,
            kind='charge',
            description=invoice.category.name,
            quantity=1,
            unit_price=invoice.amount,
        )
        Invoice.objects.using(database).filter(pk=invoice.pk).update(
            academic_year_id=invoice.term.academic_year_id,
            issue_date=issue_date,
            status='cancelled' if invoice.status == 'void' else invoice.status,
        )


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0002_term_is_current_alter_term_name_and_more'),
        ('fees', '0002_feecategory_created_at_feestructure'),
    ]

    operations = [
        migrations.AddField(
            model_name='invoice',
            name='academic_year',
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name='invoices',
                to='core.academicyear',
            ),
        ),
        migrations.AddField(
            model_name='invoice',
            name='issue_date',
            field=models.DateField(null=True),
        ),
        migrations.CreateModel(
            name='InvoiceItem',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('kind', models.CharField(choices=[('charge', 'Charge'), ('discount', 'Discount')], default='charge', max_length=10)),
                ('description', models.CharField(max_length=200)),
                ('quantity', models.PositiveIntegerField(default=1, validators=[django.core.validators.MinValueValidator(1)])),
                ('unit_price', models.DecimalField(decimal_places=2, max_digits=12, validators=[django.core.validators.MinValueValidator(Decimal('0.01'))])),
                ('category', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='invoice_items', to='fees.feecategory')),
                ('invoice', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='items', to='fees.invoice')),
            ],
            options={
                'ordering': ['id'],
                'constraints': [
                    models.CheckConstraint(condition=models.Q(('quantity__gt', 0)), name='invoice_item_quantity_positive'),
                    models.CheckConstraint(condition=models.Q(('unit_price__gt', 0)), name='invoice_item_unit_price_positive'),
                ],
            },
        ),
        migrations.RunPython(migrate_legacy_invoice_values, migrations.RunPython.noop),
        migrations.RemoveConstraint(model_name='invoice', name='invoice_amount_positive'),
        migrations.RemoveConstraint(model_name='invoice', name='one_active_category_invoice_per_term'),
        migrations.RemoveField(model_name='invoice', name='category'),
        migrations.RemoveField(model_name='invoice', name='amount'),
        migrations.AlterField(
            model_name='invoice',
            name='status',
            field=models.CharField(choices=[('draft', 'Draft'), ('issued', 'Issued'), ('cancelled', 'Cancelled')], default='draft', max_length=10),
        ),
        migrations.AlterField(
            model_name='invoice',
            name='invoice_number',
            field=models.CharField(blank=True, max_length=40, unique=True),
        ),
        migrations.AlterField(
            model_name='invoice',
            name='academic_year',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='invoices', to='core.academicyear'),
        ),
        migrations.AlterField(
            model_name='invoice',
            name='issue_date',
            field=models.DateField(default=django.utils.timezone.localdate),
        ),
        migrations.AlterModelOptions(
            name='invoice',
            options={
                'ordering': ['due_date', 'invoice_number'],
                'permissions': [('apply_invoice_discount', 'Can apply invoice discounts')],
            },
        ),
        migrations.AddIndex(
            model_name='invoice',
            index=models.Index(fields=['academic_year', 'term', 'status'], name='invoice_period_status_idx'),
        ),
        migrations.AddIndex(
            model_name='invoice',
            index=models.Index(fields=['student', 'status'], name='invoice_student_status_idx'),
        ),
    ]
