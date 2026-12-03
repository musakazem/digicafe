from django.test import TestCase

from .models import AdminProfile, EnrolledStudent, StudentProfile, User


class UserManagerTests(TestCase):
    def test_superuser_is_admin(self):
        user = User.objects.create_superuser(email='Root@ULAB.edu.bd', password='x', full_name='Root')
        self.assertEqual(user.role, User.Role.ADMIN)
        self.assertEqual(user.email, 'root@ulab.edu.bd')
        self.assertFalse(AdminProfile.objects.filter(user=user).exists())


class StudentRosterTests(TestCase):
    def test_seed_fills_roster_and_is_safe_to_rerun(self):
        from .roster import DEMO_STUDENTS, seed_students
        from .services import set_up_student_account

        total = len(DEMO_STUDENTS)
        self.assertEqual(seed_students(), (total, 0))
        self.assertEqual(EnrolledStudent.objects.count(), total)
        self.assertEqual(len({sid for sid, _ in DEMO_STUDENTS}), total)  # no duplicate IDs
        entry = EnrolledStudent.objects.get(student_id='243014007')
        self.assertEqual((entry.enrolment_year, entry.enrolment_semester), (2024, 3))
        set_up_student_account(entry, 'lentil-soup-42')
        self.assertEqual(seed_students(), (0, total))
        self.assertTrue(StudentProfile.objects.filter(student_id='243014007').exists())

    def test_student_id_format(self):
        from django.core.exceptions import ValidationError

        EnrolledStudent(student_id='243014129', full_name='A').full_clean()
        for bad in ['24301412', '2430141290', '244014129', '24301412a']:
            with self.assertRaises(ValidationError):
                EnrolledStudent(student_id=bad, full_name='A').full_clean()

    def test_students_need_no_email_but_admins_do(self):
        a = User.objects.create_user(None, 'x', full_name='A', role='student')
        b = User.objects.create_user('', 'x', full_name='B', role='student')
        self.assertEqual((a.email, b.email), (None, None))
        with self.assertRaises(ValueError):
            User.objects.create_user(None, 'x', full_name='C', role='admin')

    def test_backend_signs_in_by_student_id_only(self):
        from django.contrib.auth import authenticate
        from .services import set_up_student_account

        entry = EnrolledStudent.objects.create(student_id='243014129', full_name='Musa')
        user = set_up_student_account(entry, 'lentil-soup-42')
        self.assertEqual(authenticate(student_id='243014129', password='lentil-soup-42'), user)
        self.assertIsNone(authenticate(student_id='243014129', password='wrong'))
        self.assertIsNone(authenticate(student_id='243014999', password='lentil-soup-42'))
        User.objects.filter(pk=user.pk).update(is_active=False)
        self.assertIsNone(authenticate(student_id='243014129', password='lentil-soup-42'))
