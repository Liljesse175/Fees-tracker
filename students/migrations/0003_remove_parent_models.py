from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ('parents', '0001_initial'),
        ('students', '0002_parentprofile_parentstudent_parentprofile_students_and_more'),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[],
            state_operations=[
                migrations.DeleteModel(name='ParentStudent'),
                migrations.DeleteModel(name='ParentProfile'),
            ],
        ),
    ]
