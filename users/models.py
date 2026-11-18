from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.core.validators import RegexValidator
from django.db import models


class UserManager(BaseUserManager):
    """Admins log in with their email address; students with their student ID (see backends.py),
    so students have no email."""

    use_in_migrations = True

    def _create_user(self, email, password, **extra_fields):
        if email:
            email = self.normalize_email(email).lower()
        elif extra_fields.get('role') != User.Role.STUDENT:
            raise ValueError('An email address is required.')
        else:
            email = None  # several students without email must not collide on the unique column
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra_fields):
        extra_fields.setdefault('is_staff', False)
        extra_fields.setdefault('is_superuser', False)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault('role', User.Role.ADMIN)
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        if not extra_fields['is_staff'] or not extra_fields['is_superuser']:
            raise ValueError('A superuser must have is_staff=True and is_superuser=True.')
        return self._create_user(email, password, **extra_fields)


class User(AbstractBaseUser, PermissionsMixin):
    """Shared login for admins, students and organizations (the `users` table)."""

    class Role(models.TextChoices):
        ADMIN = 'admin', 'Admin'
        STUDENT = 'student', 'Student'
        ORGANIZATION = 'organization', 'Organization'

    # Required for admins and organizations; students sign in with their student ID instead.
    email = models.EmailField(unique=True, null=True, blank=True)
    full_name = models.CharField(max_length=150)
    role = models.CharField(max_length=20, choices=Role.choices)

    # Needed by Django's auth system and the /admin site.
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = UserManager()

    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = ['full_name']

    class Meta:
        db_table = 'users'

    def __str__(self):
        return f'{self.full_name} <{self.email}>' if self.email else self.full_name


class AdminProfile(models.Model):
    """Extra details for cafeteria staff (the `admins` table)."""

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='admin_profile')
    employee_id = models.CharField(max_length=50, unique=True)
    department = models.CharField(max_length=100, blank=True)

    class Meta:
        db_table = 'admins'

    def __str__(self):
        return f'{self.user.full_name} ({self.employee_id})'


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


class StudentProfile(models.Model):
    """Extra details for students who have set up their account (the `students` table)."""

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='student_profile')
    student_id = models.CharField(max_length=50, unique=True)
    department = models.CharField(max_length=100, blank=True)
    semester = models.PositiveSmallIntegerField(null=True, blank=True)
    phone = models.CharField(max_length=20, blank=True)

    class Meta:
        db_table = 'students'

    def __str__(self):
        return f'{self.user.full_name} ({self.student_id})'
