from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from students.models import Student


class ParentProfile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='parent_profile')
    phone = models.CharField(max_length=30, blank=True)
    is_approved = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    students = models.ManyToManyField(Student, through='ParentStudent', related_name='parent_profiles')

    class Meta:
        ordering = ['user__last_name', 'user__first_name', 'user__username']
        verbose_name = 'parent profile'
        verbose_name_plural = 'parent profiles'
        db_table = 'students_parentprofile'

    def __str__(self):
        return self.user.get_full_name() or self.user.get_username()


class ParentStudent(models.Model):
    parent = models.ForeignKey(ParentProfile, on_delete=models.CASCADE, related_name='child_links')
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='parent_links')
    relationship = models.CharField(max_length=50, blank=True)
    is_primary_contact = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['student__last_name', 'student__first_name', 'parent__user__last_name']
        constraints = [models.UniqueConstraint(fields=['parent', 'student'], name='unique_parent_student_link')]
        db_table = 'students_parentstudent'

    def clean(self):
        if self.parent_id and self.parent.user.is_staff:
            raise ValidationError({'parent': 'Staff accounts cannot be linked as parent portal accounts.'})

    def __str__(self):
        return f'{self.parent} → {self.student}'


class ParentNotification(models.Model):
    parent = models.ForeignKey(ParentProfile, on_delete=models.CASCADE, related_name='notifications')
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='parent_notifications')
    invoice = models.ForeignKey('fees.Invoice', on_delete=models.SET_NULL, null=True, blank=True, related_name='parent_notifications')
    payment = models.ForeignKey('payments.Payment', on_delete=models.SET_NULL, null=True, blank=True, related_name='parent_notifications')
    dedupe_key = models.CharField(max_length=120)
    title = models.CharField(max_length=160)
    message = models.TextField()
    target_url = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at', '-id']
        constraints = [models.UniqueConstraint(fields=['parent', 'dedupe_key'], name='unique_parent_notification_key')]

    def __str__(self):
        return f'{self.parent}: {self.title}'
