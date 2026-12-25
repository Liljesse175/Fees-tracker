from django.contrib import admin

from .models import Student


@admin.register(Student)
class StudentAdmin(admin.ModelAdmin):
    list_display = ('student_id', 'last_name', 'first_name', 'other_names', 'class_or_grade', 'status')
    list_filter = ('status', 'class_or_grade', 'gender')
    search_fields = ('student_id', 'first_name', 'last_name', 'other_names', 'email', 'guardian_name')
    readonly_fields = ('created_at', 'updated_at')

    def has_delete_permission(self, request, obj=None):
        return False
