from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q


class AcademicYear(models.Model):
    name = models.CharField(max_length=30, unique=True)
    starts_on = models.DateField()
    ends_on = models.DateField()
    is_current = models.BooleanField(default=False)

    class Meta:
        ordering = ['-starts_on']
        constraints = [
            models.CheckConstraint(condition=Q(ends_on__gte=models.F('starts_on')), name='academic_year_end_after_start'),
            models.UniqueConstraint(fields=['is_current'], condition=Q(is_current=True), name='one_current_academic_year'),
        ]

    def clean(self):
        errors = {}
        if self.starts_on and self.ends_on:
            if self.ends_on < self.starts_on:
                errors['ends_on'] = 'End date must be on or after the start date.'
            elif AcademicYear.objects.filter(
                starts_on__lte=self.ends_on,
                ends_on__gte=self.starts_on,
            ).exclude(pk=self.pk).exists():
                errors['starts_on'] = 'Academic year dates cannot overlap another academic year.'
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Term(models.Model):
    class Name(models.TextChoices):
        FIRST = 'first', 'First'
        SECOND = 'second', 'Second'
        THIRD = 'third', 'Third'

    academic_year = models.ForeignKey(AcademicYear, on_delete=models.PROTECT, related_name='terms')
    name = models.CharField(max_length=10, choices=Name.choices)
    starts_on = models.DateField()
    ends_on = models.DateField()
    is_current = models.BooleanField(default=False)

    class Meta:
        ordering = ['starts_on']
        constraints = [
            models.UniqueConstraint(fields=['academic_year', 'name'], name='unique_term_name_per_year'),
            models.CheckConstraint(condition=Q(ends_on__gte=models.F('starts_on')), name='term_end_after_start'),
            models.UniqueConstraint(fields=['is_current'], condition=Q(is_current=True), name='one_current_term'),
        ]

    def clean(self):
        errors = {}
        if self.starts_on and self.ends_on and self.ends_on < self.starts_on:
            errors['ends_on'] = 'End date must be on or after the start date.'
        if self.academic_year_id and self.starts_on and self.ends_on:
            year = self.academic_year
            if self.starts_on < year.starts_on or self.ends_on > year.ends_on:
                errors['starts_on'] = 'Term dates must fall within the academic year.'
            elif Term.objects.filter(
                academic_year_id=self.academic_year_id,
                starts_on__lte=self.ends_on,
                ends_on__gte=self.starts_on,
            ).exclude(pk=self.pk).exists():
                errors['starts_on'] = 'Term dates cannot overlap another term in the same academic year.'
        if self.is_current and Term.objects.filter(is_current=True).exclude(pk=self.pk).exists():
            errors['is_current'] = 'Only one term can be marked current.'
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.get_name_display()} {self.academic_year.name}'
