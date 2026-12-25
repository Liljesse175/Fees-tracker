import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def move_parent_content_types(apps, schema_editor):
    ContentType = apps.get_model('contenttypes', 'ContentType')
    ContentType.objects.filter(
        app_label='students', model__in=('parentprofile', 'parentstudent'),
    ).update(app_label='parents')


def restore_parent_content_types(apps, schema_editor):
    ContentType = apps.get_model('contenttypes', 'ContentType')
    ContentType.objects.filter(
        app_label='parents', model__in=('parentprofile', 'parentstudent'),
    ).update(app_label='students')


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ('students', '0002_parentprofile_parentstudent_parentprofile_students_and_more'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RunPython(move_parent_content_types, restore_parent_content_types),
        migrations.SeparateDatabaseAndState(
            database_operations=[],
            state_operations=[
                migrations.CreateModel(
                    name='ParentProfile',
                    fields=[
                        ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                        ('phone', models.CharField(blank=True, max_length=30)),
                        ('is_approved', models.BooleanField(default=False)),
                        ('created_at', models.DateTimeField(auto_now_add=True)),
                        ('user', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='parent_profile', to=settings.AUTH_USER_MODEL)),
                    ],
                    options={
                        'verbose_name': 'parent profile',
                        'verbose_name_plural': 'parent profiles',
                        'ordering': ['user__last_name', 'user__first_name', 'user__username'],
                        'db_table': 'students_parentprofile',
                    },
                ),
                migrations.CreateModel(
                    name='ParentStudent',
                    fields=[
                        ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                        ('relationship', models.CharField(blank=True, max_length=50)),
                        ('is_primary_contact', models.BooleanField(default=False)),
                        ('created_at', models.DateTimeField(auto_now_add=True)),
                        ('parent', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='child_links', to='parents.parentprofile')),
                        ('student', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='parent_links', to='students.student')),
                    ],
                    options={
                        'ordering': ['student__last_name', 'student__first_name', 'parent__user__last_name'],
                        'db_table': 'students_parentstudent',
                    },
                ),
                migrations.AddField(
                    model_name='parentprofile',
                    name='students',
                    field=models.ManyToManyField(related_name='parent_profiles', through='parents.ParentStudent', to='students.student'),
                ),
                migrations.AddConstraint(
                    model_name='parentstudent',
                    constraint=models.UniqueConstraint(fields=('parent', 'student'), name='unique_parent_student_link'),
                ),
            ],
        ),
    ]
