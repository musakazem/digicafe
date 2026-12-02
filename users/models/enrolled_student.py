from django.core.validators import RegexValidator
from django.db import models

from .student_profile import StudentProfile

STUDENT_ID_FORMAT = RegexValidator(
    r'^\d{2}[1-3]\d{6}$',
    'A student ID has 9 digits: the enrolment year, the semester (1, 2 or 3), then 6 more digits.',
)


class EnrolledStudent(models.Model):
    """The roster of students the university has enrolled (the `enrolled_students` table).

    Loaded in advance (see the seed_students command). A student's account (User +
    StudentProfile) is created the first time they sign in and choose a password.

    Student ID 243014129: 24 = enrolled in 2024, 3 = third semester of that year,
    014 = programme, 129 = serial number.
    """

    student_id = models.CharField(max_length=9, unique=True, validators=[STUDENT_ID_FORMAT])
    full_name = models.CharField(max_length=150)
    department = models.CharField(max_length=100, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'enrolled_students'
        ordering = ['student_id']

    def __str__(self):
        return f'{self.full_name} ({self.student_id})'

    @property
    def enrolment_year(self) -> int:
        return 2000 + int(self.student_id[:2])

    @property
    def enrolment_semester(self) -> int:
        """1, 2 or 3: the semester of the enrolment year."""
        return int(self.student_id[2])

    @property
    def has_account(self) -> bool:
        return StudentProfile.objects.filter(student_id=self.student_id).exists()
