"""Orders paid before pickup codes existed get one now, so they can still be picked up."""
import secrets

from django.db import migrations


def give_codes(apps, schema_editor):
    Reservation = apps.get_model('reservations', 'Reservation')
    taken = set(Reservation.objects.filter(status='paid').exclude(pickup_code='').values_list('pickup_code', flat=True))
    for reservation in Reservation.objects.filter(status='paid', pickup_code=''):
        code = f'{secrets.randbelow(10 ** 6):06d}'
        while code in taken:
            code = f'{secrets.randbelow(10 ** 6):06d}'
        taken.add(code)
        reservation.pickup_code = code
        reservation.save(update_fields=['pickup_code'])


class Migration(migrations.Migration):

    dependencies = [
        ('reservations', '0002_pickup_code'),
    ]

    operations = [
        migrations.RunPython(give_codes, migrations.RunPython.noop),
    ]
