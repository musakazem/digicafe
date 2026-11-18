from django.core.management.base import BaseCommand

from users.roster import DEMO_STUDENTS, seed_students


class Command(BaseCommand):
    help = (
        'Fill the enrolled_students roster with demo students. Safe to run again: existing IDs '
        'keep their accounts and only have their name updated.'
    )

    def handle(self, *args, **options):
        created, updated = seed_students()
        self.stdout.write(self.style.SUCCESS(
            f'Roster: {created} students added, {updated} already there ({len(DEMO_STUDENTS)} in the demo list).'
        ))
        self.stdout.write(f'Example: sign in at /web/student/login/ with student ID {DEMO_STUDENTS[0][0]} '
                          f'({DEMO_STUDENTS[0][1]}) and choose a password.')
