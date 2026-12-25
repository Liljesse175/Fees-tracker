from django.contrib import admin

from .models import ParentNotification, ParentProfile, ParentStudent


class ParentStudentInline(admin.TabularInline):
    model = ParentStudent
    extra = 1
    autocomplete_fields = ('student',)


@admin.register(ParentProfile)
class ParentProfileAdmin(admin.ModelAdmin):
    list_display = ('user', 'phone', 'is_approved', 'created_at')
    list_filter = ('is_approved',)
    search_fields = ('user__username', 'user__first_name', 'user__last_name', 'user__email', 'phone')
    autocomplete_fields = ('user',)
    readonly_fields = ('created_at',)
    inlines = (ParentStudentInline,)


@admin.register(ParentStudent)
class ParentStudentAdmin(admin.ModelAdmin):
    list_display = ('parent', 'student', 'relationship', 'is_primary_contact')
    list_filter = ('relationship', 'is_primary_contact')
    search_fields = ('parent__user__username', 'parent__user__last_name', 'student__student_id', 'student__last_name')
    autocomplete_fields = ('parent', 'student')


@admin.register(ParentNotification)
class ParentNotificationAdmin(admin.ModelAdmin):
    list_display = ('title', 'parent', 'student', 'created_at', 'read_at')
    list_filter = ('created_at', 'read_at')
    search_fields = ('parent__user__username', 'student__student_id', 'title', 'message')
    readonly_fields = ('created_at', 'read_at')
