from django.contrib import admin

from .models import Payment, PaymentAccount, PaymentAllocation, PaymentReversal, StudentCreditTransaction


class PaymentAllocationInline(admin.TabularInline):
    model = PaymentAllocation
    extra = 0
    can_delete = False
    readonly_fields = ('payment', 'invoice', 'amount', 'allocated_at')

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(PaymentAccount)
class PaymentAccountAdmin(admin.ModelAdmin):
    list_display = ('name', 'account_type', 'currency', 'is_active')
    list_filter = ('account_type', 'currency', 'is_active')
    search_fields = ('name',)


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ('reference', 'student', 'account', 'method', 'amount', 'received_at', 'status')
    list_filter = ('status', 'account__account_type', 'received_at')
    search_fields = ('reference', 'student__student_id', 'student__first_name', 'student__last_name')
    readonly_fields = tuple(field.name for field in Payment._meta.fields)
    inlines = [PaymentAllocationInline]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PaymentReversal)
class PaymentReversalAdmin(admin.ModelAdmin):
    list_display = ('payment', 'reversed_by', 'reversed_at')
    readonly_fields = ('payment', 'reversed_by', 'reason', 'reversed_at')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(StudentCreditTransaction)
class StudentCreditTransactionAdmin(admin.ModelAdmin):
    list_display = ('student', 'payment', 'kind', 'invoice', 'amount', 'created_at')
    list_filter = ('kind', 'created_at')
    search_fields = ('student__student_id', 'student__last_name', 'payment__reference', 'invoice__invoice_number')
    readonly_fields = tuple(field.name for field in StudentCreditTransaction._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
