from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import Student


class StudentModelTests(TestCase):
    def test_full_name_includes_optional_other_names(self):
        student = Student(
            student_id='ST-001',
            first_name='Ama',
            other_names='Akua',
            last_name='Mensah',
            class_or_grade='JHS 1',
        )
        self.assertEqual(student.full_name, 'Ama Akua Mensah')

    def test_student_defaults_to_active(self):
        student = Student.objects.create(
            student_id='ST-002',
            first_name='Kojo',
            last_name='Boateng',
            class_or_grade='Primary 4',
        )
        self.assertEqual(student.status, Student.Status.ACTIVE)


class StudentViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser(
            username='admin', email='admin@example.com', password='GoodPassword123!',
        )
        self.client.force_login(self.user)
        self.student = Student.objects.create(
            student_id='ST-100',
            first_name='Esi',
            last_name='Owusu',
            class_or_grade='JHS 2',
        )

    def test_student_list_shows_records(self):
        response = self.client.get(reverse('students:list'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'ST-100')
        self.assertContains(response, 'Esi Owusu')

    def test_student_search_filters_by_id(self):
        response = self.client.get(reverse('students:list'), {'q': 'ST-100'})
        self.assertContains(response, 'Esi Owusu')

    def test_student_profile_is_available(self):
        response = self.client.get(reverse('students:detail', args=[self.student.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'JHS 2')

    def test_student_record_is_not_deleted_by_ui(self):
        response = self.client.post(reverse('students:update', args=[self.student.pk]), {
            'student_id': 'ST-100',
            'first_name': 'Esi',
            'last_name': 'Owusu',
            'class_or_grade': 'JHS 2',
            'status': Student.Status.INACTIVE,
            'enrollment_date': self.student.enrollment_date.isoformat(),
        })
        self.assertEqual(response.status_code, 302)
        self.student.refresh_from_db()
        self.assertEqual(self.student.status, Student.Status.INACTIVE)
        self.assertTrue(Student.objects.filter(pk=self.student.pk).exists())

    def test_student_views_require_login(self):
        self.client.logout()
        response = self.client.get(reverse('students:list'))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse('accounts:login'), response.url)
