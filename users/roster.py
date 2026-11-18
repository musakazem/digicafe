"""Demo roster of enrolled students (see the seed_students command)."""
from django.db import transaction

from .models import EnrolledStudent

# 20 students across four intakes. ID = YY + semester (1-3) + programme 014 + serial.
DEMO_STUDENTS = [
    ('221014003', 'Tanvir Hasan'),
    ('221014017', 'Farhana Akter'),
    ('222014008', 'Mehedi Rahman'),
    ('222014021', 'Nusrat Jahan'),
    ('223014005', 'Sakib Al Mamun'),
    ('231014012', 'Tasnim Ferdous'),
    ('231014030', 'Arif Hossain'),
    ('232014004', 'Sumaiya Islam'),
    ('232014019', 'Rakibul Islam'),
    ('233014026', 'Jannatul Ferdous'),
    ('241014002', 'Imran Khan'),
    ('241014015', 'Sadia Afrin'),
    ('242014011', 'Mahmudul Hasan'),
    ('242014033', 'Lamia Chowdhury'),
    ('243014007', 'Shafiqul Alam'),
    ('243014024', 'Raisa Tabassum'),
    ('251014006', 'Ayon Saha'),
    ('251014018', 'Maliha Rahman'),
    ('252014009', 'Fahim Ahmed'),
    ('252014027', 'Tahsin Kabir'),
    ('243014129', 'Muhammad Musa Kazem'),
    ('243014130', 'Mahir'),
    ('243014131', 'Ela'),
    ('243014132', 'Sara'),
]


@transaction.atomic
def seed_students(students=DEMO_STUDENTS) -> tuple[int, int]:
    """Adds the students to the roster, or updates their names. Never touches accounts.

    Returns (created, updated).
    """
    created = updated = 0
    for student_id, full_name in students:
        roster_entry = EnrolledStudent(student_id=student_id, full_name=full_name)
        roster_entry.full_clean(exclude=['department'], validate_unique=False)
        _, was_created = EnrolledStudent.objects.update_or_create(
            student_id=student_id, defaults={'full_name': full_name}
        )
        created += was_created
        updated += not was_created
    return created, updated
