from django.db import models

from .user import User


class AdminProfile(models.Model):
    """Extra details for cafeteria staff (the `admins` table)."""

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='admin_profile')
    faculty_id = models.CharField(max_length=50, unique=True)
    department = models.CharField(max_length=100, blank=True)

    class Meta:
        db_table = 'admins'

    def __str__(self):
        return f'{self.user.full_name} ({self.faculty_id})'
