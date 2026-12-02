from django.db import IntegrityError, transaction

import secrets

from .models import AdminProfile, EnrolledStudent, OrganizationProfile, StudentProfile, User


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


#: Range a student can set as their daily calorie limit.
CALORIE_LIMIT_RANGE = (800, 6000)


def set_daily_calorie_limit(student: StudentProfile, kcal: int | None) -> StudentProfile:
    """Sets (or with None, clears) the most kcal a student wants to eat in a day."""
    low, high = CALORIE_LIMIT_RANGE
    if kcal is not None and not low <= kcal <= high:
        raise ValueError(f'A daily limit must be between {low} and {high} kcal.')
    student.daily_calorie_limit = kcal
    student.save(update_fields=['daily_calorie_limit'])
    return student


# --- Staff and partner accounts (admin Users page) -----------------------------------------

class AccountError(Exception):
    """A message that is safe to show to the admin."""


#: Shortest password an admin can set for a new admin or organization account.
MIN_PASSWORD_LENGTH = 8


def generate_password() -> str:
    """12 URL-safe characters, for an account whose password the admin left empty."""
    return secrets.token_urlsafe(9)


def _check_new_email(email: str) -> str:
    email = email.strip().lower()
    if User.objects.filter(email__iexact=email).exists():
        raise AccountError(f'{email} already has an account.')
    return email


@transaction.atomic
def create_admin_account(*, email, full_name, password, faculty_id, department='') -> User:
    """A cafeteria admin who signs in with email and password at /web/login/.

    Not a Django /admin/ superuser: they get the admin pages of the web app only.
    """
    email = _check_new_email(email)
    faculty_id = faculty_id.strip()
    if AdminProfile.objects.filter(faculty_id__iexact=faculty_id).exists():
        raise AccountError(f'Faculty ID {faculty_id} already belongs to another admin.')
    try:
        user = User.objects.create_user(email, password, full_name=full_name.strip(), role=User.Role.ADMIN)
        AdminProfile.objects.create(user=user, faculty_id=faculty_id, department=department.strip())
    except IntegrityError:  # someone used the same email or faculty ID a moment ago
        raise AccountError('That email or faculty ID was just taken. Check the list and try again.')
    return user


@transaction.atomic
def create_organization_account(*, email, full_name, password, contact_person='', phone='', address='') -> User:
    """A partner organization that signs in with email and password and claims donated meals."""
    email = _check_new_email(email)
    try:
        user = User.objects.create_user(email, password, full_name=full_name.strip(), role=User.Role.ORGANIZATION)
    except IntegrityError:
        raise AccountError('That email was just taken. Check the list and try again.')
    OrganizationProfile.objects.create(
        user=user, contact_person=contact_person.strip(), phone=phone.strip(), address=address.strip(),
    )
    return user
