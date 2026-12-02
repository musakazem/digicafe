from django.db import models

from .user import User


class StudentProfile(models.Model):
    """Extra details for students who have set up their account (the `students` table)."""

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='student_profile')
    student_id = models.CharField(max_length=50, unique=True)
    department = models.CharField(max_length=100, blank=True)
    semester = models.PositiveSmallIntegerField(null=True, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    # The most kcal the student wants to eat in a day. Going over it sends them a notification. Optional.
    daily_calorie_limit = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        db_table = 'students'

    def __str__(self):
        return f'{self.user.full_name} ({self.student_id})'
