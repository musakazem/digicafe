from django.db import IntegrityError, transaction

from .models import EnrolledStudent, StudentProfile, User


class AccountAlreadySetUp(Exception):
    """The student ID already has a password; the student should sign in with it."""


def set_up_student_account(roster_entry: EnrolledStudent, password: str) -> User:
    """First sign-in: creates the student's account from the roster with the chosen password.

    There is deliberately no extra identity check yet (decided 2026-11-19): whoever enters an
    unclaimed student ID first sets its password.
    """
    try:
        with transaction.atomic():
            if StudentProfile.objects.filter(student_id=roster_entry.student_id).exists():
                raise AccountAlreadySetUp
            user = User.objects.create_user(
                None, password, full_name=roster_entry.full_name, role=User.Role.STUDENT
            )
            StudentProfile.objects.create(
                user=user, student_id=roster_entry.student_id, department=roster_entry.department
            )
            return user
    except IntegrityError:  # someone set it up at the same moment
        raise AccountAlreadySetUp
