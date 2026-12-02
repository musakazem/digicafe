from django.conf import settings
from django.db import models
from django.utils import timezone


class Notification(models.Model):
    """Something a user should know about, shown in the bell tray (the `notifications` table)."""

    class Kind(models.TextChoices):
        CALORIE_LIMIT = 'calorie_limit', 'Calorie limit crossed'
        PAYMENT_DUE = 'payment_due', 'Reservation waiting for payment'

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='notifications')
    kind = models.CharField(max_length=30, choices=Kind.choices)
    # What it is about, e.g. "calorie_limit:2026-12-02" or "payment_due:42". A user has at most
    # one notification per key, so syncing again never makes duplicates.
    key = models.CharField(max_length=100)
    title = models.CharField(max_length=200)
    body = models.CharField(max_length=500, blank=True)
    url = models.CharField(max_length=300, blank=True)  # where opening it takes the user
    created_at = models.DateTimeField(default=timezone.now)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'notifications'
        ordering = ['-created_at', '-id']
        constraints = [models.UniqueConstraint(fields=['user', 'key'], name='one_notification_per_key')]

    def __str__(self):
        return f'{self.user}: {self.title}'

    @property
    def is_read(self) -> bool:
        return self.read_at is not None
