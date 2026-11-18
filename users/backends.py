from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend

from .models import StudentProfile


class StudentIdBackend(ModelBackend):
    """Signs students in with their student ID and password.

    authenticate(request, student_id='243014129', password='...'). Admins keep using the
    default ModelBackend with their email.
    """

    def authenticate(self, request, student_id=None, password=None, **kwargs):
        if not student_id or password is None:
            return None
        profile = StudentProfile.objects.select_related('user').filter(student_id=student_id.strip()).first()
        if profile is None:
            # Run the hasher anyway so a missing ID takes as long as a wrong password.
            get_user_model()().set_password(password)
            return None
        user = profile.user
        if user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None
