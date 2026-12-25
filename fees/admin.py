from django.contrib import admin

from .models import FeeCategory, FeeStructure, Invoice, InvoiceItem


@admin.register(FeeCategory)
class FeeCategoryAdmin(admin.ModelAdmin):
    list_display = ('name', 'is_active', 'created_at')
    list_filter = ('is_active',)
    search_fields = ('name',)
    readonly_fields = ('created_at',)


@admin.register(FeeStructure)
class FeeStructureAdmin(admin.ModelAdmin):
    list_display = (
        'category', 'class_or_grade', 'academic_year', 'term', 'amount',
        'is_mandatory', 'is_active',
    )
    list_filter = ('academic_year', 'term', 'class_or_grade', 'is_mandatory', 'is_active')
    search_fields = ('category__name', 'class_or_grade')
    readonly_fields = ('created_at', 'updated_at')
    list_select_related = ('category', 'academic_year', 'term')


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    class InvoiceItemInline(admin.TabularInline):
        model = InvoiceItem
        extra = 0
        fields = ('kind', 'category', 'description', 'quantity', 'unit_price', 'line_total')
        readonly_fields = ('kind', 'category', 'description', 'quantity', 'unit_price', 'line_total')
        can_delete = False

        def has_add_permission(self, request, obj=None):
            return False

        def has_delete_permission(self, request, obj=None):
            return False

    list_display = ('invoice_number', 'student', 'academic_year', 'term', 'total_amount', 'payment_status', 'status')
    list_filter = ('status', 'academic_year', 'term')
    search_fields = ('invoice_number', 'student__student_id', 'student__first_name', 'student__last_name')
    list_select_related = ('student', 'academic_year', 'term')
    readonly_fields = (
        'invoice_number', 'student', 'academic_year', 'term', 'issue_date', 'due_date',
        'status', 'notes', 'created_at', 'total_amount', 'amount_paid', 'balance_due',
        'payment_status',
    )
    fields = readonly_fields
    inlines = [InvoiceItemInline]

    def has_delete_permission(self, request, obj=None):
        return False

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return request.user.has_perm('fees.view_invoice')
