from django.contrib import admin

from .models import AcademicYear, Term


class TermInline(admin.TabularInline):
    model = Term
    extra = 0


@admin.register(AcademicYear)
class AcademicYearAdmin(admin.ModelAdmin):
    list_display = ('name', 'starts_on', 'ends_on', 'is_current')
    list_filter = ('is_current',)
    inlines = [TermInline]


@admin.register(Term)
class TermAdmin(admin.ModelAdmin):
    list_display = ('name', 'academic_year', 'starts_on', 'ends_on', 'is_current')
    list_filter = ('academic_year', 'is_current')
