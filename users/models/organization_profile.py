from django.db import models

from .user import User


class OrganizationProfile(models.Model):
    """A partner organization that collects donated meals (the `organizations` table).

    The organization's name is its user's full_name; it signs in with its email address.
    """

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='organization_profile')
    contact_person = models.CharField(max_length=150, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    address = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'organizations'

    def __str__(self):
        return self.user.full_name

    @property
    def name(self):
        return self.user.full_name
