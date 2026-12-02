"""Creates a partner organization's account, so it can sign in and claim donated meals.

    python manage.py create_organization food@shelter.org "Dhaka Shelter" --contact "Rahim Uddin" --phone 01711000000

Without --password a random one is made and printed once; pass it on to the organization.
Run it again with the same email to update the details (and, with --password, reset the password).
"""
import secrets

from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.core.exceptions import ValidationError
from django.db import transaction

from users.models import OrganizationProfile, User


class Command(BaseCommand):
    help = "Create or update a partner organization's account (signs in with email and password)."

    def add_arguments(self, parser):
        parser.add_argument('email')
        parser.add_argument('name', help="The organization's name, as admins and the portal show it")
        parser.add_argument('--contact', default='', help='Contact person')
        parser.add_argument('--phone', default='')
        parser.add_argument('--address', default='')
        parser.add_argument('--password', help='Leave out to generate one (new accounts only)')

    @transaction.atomic
    def handle(self, *args, email, name, contact, phone, address, password, **options):
        email = email.strip().lower()
        try:
            validate_email(email)
        except ValidationError:
            raise CommandError(f'"{email}" is not a valid email address.')
        name = ' '.join(name.split())
        if not name:
            raise CommandError('Give the organization a name.')

        user = User.objects.filter(email=email).first()
        if user is not None and user.role != User.Role.ORGANIZATION:
            raise CommandError(f'{email} already belongs to a {user.get_role_display().lower()} account.')
        created = user is None
        if created:
            password = password or secrets.token_urlsafe(9)
            user = User.objects.create_user(email=email, password=password, full_name=name,
                                            role=User.Role.ORGANIZATION)
        else:
            user.full_name = name
            user.is_active = True
            if password:
                user.set_password(password)
            user.save()
        OrganizationProfile.objects.update_or_create(
            user=user, defaults={'contact_person': contact, 'phone': phone, 'address': address},
        )

        self.stdout.write(self.style.SUCCESS(f"{'Created' if created else 'Updated'} {name} ({email})."))
        if password:
            self.stdout.write(f'Password: {password}')
