from datetime import date, timedelta
from decimal import Decimal
from unittest import mock

from django.test import TestCase
from django.urls import reverse

from menu.models import MenuItem
from users.models import User

from .models import DonationMenu, DonationMenuItem
from .services import (
    DonationError,
    add_donation_menu_item,
    donation_days,
    publish_donation_menu,
    remove_donation_menu_item,
)

TODAY = date(2026, 12, 3)  # a Thursday


def at_today(test):
    return mock.patch('menu.calendar.today', return_value=TODAY)(test)


@at_today
class DonationMenuServiceTests(TestCase):
    def setUp(self):
        self.dish = MenuItem.objects.create(name='Khichuri', price=Decimal('60'), category='lunch')

    def test_only_today_and_tomorrow(self, _today):
        self.assertEqual(donation_days(), [TODAY, TODAY + timedelta(days=1)])
        for day in (TODAY - timedelta(days=1), TODAY + timedelta(days=2)):
            with self.assertRaises(DonationError):
                add_donation_menu_item(date=day, menu_item=self.dish, available_quantity=5)

    def test_add_creates_one_menu_per_day(self, _today):
        add_donation_menu_item(date=TODAY, menu_item=self.dish, available_quantity=5)
        other = MenuItem.objects.create(name='Paratha', price=Decimal('20'), category='breakfast')
        add_donation_menu_item(date=TODAY, menu_item=other, available_quantity=10)
        self.assertEqual(DonationMenu.objects.count(), 1)
        self.assertEqual(DonationMenuItem.objects.count(), 2)  # breakfast and lunch dishes together

    def test_same_dish_twice_is_refused(self, _today):
        add_donation_menu_item(date=TODAY, menu_item=self.dish, available_quantity=5)
        with self.assertRaises(DonationError):
            add_donation_menu_item(date=TODAY, menu_item=self.dish, available_quantity=3)

    def test_publish_then_no_removing(self, _today):
        entry = add_donation_menu_item(date=TODAY, menu_item=self.dish, available_quantity=5)
        menu = publish_donation_menu(entry.donation_menu_id)
        self.assertTrue(menu.is_published)
        with self.assertRaises(DonationError):
            remove_donation_menu_item(entry.id)

    def test_empty_menu_cannot_be_published(self, _today):
        menu = DonationMenu.objects.create(date=TODAY)
        with self.assertRaises(DonationError):
            publish_donation_menu(menu.id)

    def test_draft_dish_can_be_removed(self, _today):
        entry = add_donation_menu_item(date=TODAY, menu_item=self.dish, available_quantity=5)
        remove_donation_menu_item(entry.id)
        self.assertFalse(DonationMenuItem.objects.exists())


@at_today
class DonationsPageTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(email='admin@example.com', password='pw', full_name='Admin',
                                              role=User.Role.ADMIN)
        self.client.force_login(self.admin)
        self.dish = MenuItem.objects.create(name='Khichuri', price=Decimal('60'), category='lunch')
        self.url = reverse('web:admin-donations')

    def test_shows_today_and_tomorrow(self, _today):
        response = self.client.get(self.url)
        self.assertContains(response, 'Today')
        self.assertContains(response, 'Tomorrow')
        self.assertContains(response, 'Thursday 3 December')
        self.assertContains(response, 'Friday 4 December')
        self.assertContains(response, 'normally closed on Fridays')

    def test_add_and_publish(self, _today):
        cell = 'donate-20261203'
        response = self.client.post(reverse('web:add-donation-item'), {
            'cell': cell, f'{cell}-date': '2026-12-03', f'{cell}-menu_item': self.dish.id, f'{cell}-quantity': '12',
        })
        self.assertRedirects(response, self.url)
        menu = DonationMenu.objects.get()
        self.assertEqual(menu.items.get().available_quantity, 12)
        self.assertContains(self.client.get(self.url), 'Draft')
        self.client.post(reverse('web:publish-donations', args=[menu.id]))
        menu.refresh_from_db()
        self.assertTrue(menu.is_published)

    def test_bad_form_reopens_dialog(self, _today):
        cell = 'donate-20261203'
        response = self.client.post(reverse('web:add-donation-item'), {
            'cell': cell, f'{cell}-date': '2026-12-03', f'{cell}-menu_item': self.dish.id, f'{cell}-quantity': '0',
        })
        self.assertEqual(response.status_code, 400)
        self.assertContains(response, 'data-auto-open', status_code=400)
        self.assertContains(response, 'Must be at least 1', status_code=400)

    def test_students_are_sent_away(self, _today):
        student = User.objects.create_user(email='s@example.com', password='pw', full_name='S', role=User.Role.STUDENT)
        self.client.force_login(student)
        self.assertRedirects(self.client.get(self.url), reverse('web:home'), fetch_redirect_response=False)


# --- Partner organizations ------------------------------------------------------------------

from django.core.management import call_command  # noqa: E402

from donations.models import DonationClaim  # noqa: E402
from donations.services import cancel_claim, claim_donation, confirm_claim_pickup  # noqa: E402
from users.models import OrganizationProfile  # noqa: E402


def make_org(email='food@shelter.org', name='Dhaka Shelter'):
    user = User.objects.create_user(email=email, password='pw', full_name=name, role=User.Role.ORGANIZATION)
    return OrganizationProfile.objects.create(user=user, contact_person='Rahim', phone='01711000000')


@at_today
class ClaimServiceTests(TestCase):
    def setUp(self):
        self.dish = MenuItem.objects.create(name='Khichuri', price=Decimal('60'), category='lunch')
        self.entry = add_donation_menu_item(date=TODAY, menu_item=self.dish, available_quantity=10)
        publish_donation_menu(self.entry.donation_menu_id)
        self.org = make_org()
        self.admin = User.objects.create_user(email='a@example.com', password='pw', full_name='Admin', role=User.Role.ADMIN)

    def test_claim_takes_plates_and_gets_a_code(self, _today):
        claim = claim_donation(organization=self.org, item_id=self.entry.id, quantity=4)
        self.assertEqual(claim.status, DonationClaim.Status.RESERVED)
        self.assertRegex(claim.pickup_code, r'^\d{6}$')
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.available_quantity, 6)

    def test_cannot_claim_more_than_left(self, _today):
        with self.assertRaisesMessage(DonationError, 'Only 10 plates'):
            claim_donation(organization=self.org, item_id=self.entry.id, quantity=11)

    def test_cannot_claim_from_a_draft(self, _today):
        other = MenuItem.objects.create(name='Dal', price=Decimal('30'), category='lunch')
        draft = add_donation_menu_item(date=TODAY + timedelta(days=1), menu_item=other, available_quantity=5)
        with self.assertRaises(DonationError):
            claim_donation(organization=self.org, item_id=draft.id, quantity=1)

    def test_cancel_puts_plates_back(self, _today):
        claim = claim_donation(organization=self.org, item_id=self.entry.id, quantity=4)
        cancel_claim(organization=self.org, claim_id=claim.id)
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.available_quantity, 10)
        with self.assertRaises(DonationError):
            cancel_claim(organization=self.org, claim_id=claim.id)

    def test_other_orgs_cannot_cancel(self, _today):
        claim = claim_donation(organization=self.org, item_id=self.entry.id, quantity=1)
        with self.assertRaises(DonationError):
            cancel_claim(organization=make_org('x@y.org', 'Other'), claim_id=claim.id)

    def test_pickup_only_once(self, _today):
        claim = claim_donation(organization=self.org, item_id=self.entry.id, quantity=1)
        confirm_claim_pickup(claim_id=claim.id, code=claim.pickup_code, admin=self.admin)
        claim.refresh_from_db()
        self.assertEqual(claim.status, DonationClaim.Status.COMPLETED)
        with self.assertRaises(DonationError):
            confirm_claim_pickup(claim_id=claim.id, code=claim.pickup_code, admin=self.admin)

    def test_codes_never_clash_with_paid_student_orders(self, _today):
        from reservations.services import pickup_code_in_use

        codes = iter(['111111', '111111', '222222'])
        with mock.patch('reservations.services._new_pickup_code', side_effect=lambda: next(codes)):
            first = claim_donation(organization=self.org, item_id=self.entry.id, quantity=1)
            second = claim_donation(organization=self.org, item_id=self.entry.id, quantity=1)
        self.assertEqual((first.pickup_code, second.pickup_code), ('111111', '222222'))
        self.assertTrue(pickup_code_in_use('111111'))


@at_today
class OrganizationPortalTests(TestCase):
    def setUp(self):
        self.dish = MenuItem.objects.create(name='Khichuri', price=Decimal('60'), category='lunch')
        self.entry = add_donation_menu_item(date=TODAY, menu_item=self.dish, available_quantity=10)
        publish_donation_menu(self.entry.donation_menu_id)
        self.org = make_org()
        self.client.force_login(self.org.user)

    def test_home_sends_organizations_to_their_portal(self, _today):
        self.assertRedirects(self.client.get(reverse('web:home')), reverse('web:org-menu'))

    def test_menu_shows_published_dishes_only(self, _today):
        other = MenuItem.objects.create(name='Secret Dal', price=Decimal('30'), category='lunch')
        add_donation_menu_item(date=TODAY + timedelta(days=1), menu_item=other, available_quantity=5)
        response = self.client.get(reverse('web:org-menu'))
        self.assertContains(response, 'Khichuri')
        self.assertContains(response, '10 plates left')
        self.assertNotContains(response, 'Secret Dal')

    def test_claim_then_see_code_and_cancel(self, _today):
        response = self.client.post(reverse('web:org-claim'), {'item': self.entry.id, 'quantity': '3'})
        self.assertRedirects(response, reverse('web:org-claims'))
        claim = DonationClaim.objects.get()
        page = self.client.get(reverse('web:org-claims'))
        self.assertContains(page, f'{claim.pickup_code[:3]} {claim.pickup_code[3:]}')
        self.assertContains(page, 'Ready to collect')
        self.client.post(reverse('web:org-cancel-claim', args=[claim.id]))
        claim.refresh_from_db()
        self.assertEqual(claim.status, DonationClaim.Status.CANCELLED)

    def test_too_many_plates_reopens_dialog(self, _today):
        response = self.client.post(reverse('web:org-claim'), {'item': self.entry.id, 'quantity': '50'})
        self.assertContains(response, 'Only 10 plates', status_code=400)
        self.assertContains(response, 'data-auto-open', status_code=400)

    def test_students_and_guests_are_kept_out(self, _today):
        student = User.objects.create_user(email=None, password='pw', full_name='S', role=User.Role.STUDENT)
        self.client.force_login(student)
        self.assertRedirects(self.client.get(reverse('web:org-menu')), reverse('web:home'), fetch_redirect_response=False)
        self.client.logout()
        self.assertEqual(self.client.get(reverse('web:org-menu')).status_code, 302)


@at_today
class PickupPageClaimTests(TestCase):
    def setUp(self):
        dish = MenuItem.objects.create(name='Khichuri', price=Decimal('60'), category='lunch')
        entry = add_donation_menu_item(date=TODAY, menu_item=dish, available_quantity=10)
        publish_donation_menu(entry.donation_menu_id)
        self.claim = claim_donation(organization=make_org(), item_id=entry.id, quantity=5)
        admin = User.objects.create_user(email='a@example.com', password='pw', full_name='Admin', role=User.Role.ADMIN)
        self.client.force_login(admin)
        self.url = reverse('web:admin-pickup')

    def test_find_and_confirm_a_claim(self, _today):
        response = self.client.post(self.url, {'step': 'find', 'code': self.claim.pickup_code})
        self.assertContains(response, 'Dhaka Shelter')
        self.assertContains(response, '5 × Khichuri')
        self.assertContains(response, 'name="kind" value="claim"')
        response = self.client.post(self.url, {'step': 'confirm', 'kind': 'claim', 'order': self.claim.id,
                                               'code': self.claim.pickup_code}, follow=True)
        self.assertContains(response, 'Picked up: 5 × Khichuri for Dhaka Shelter')
        self.claim.refresh_from_db()
        self.assertEqual(self.claim.status, DonationClaim.Status.COMPLETED)

    def test_used_claim_code_is_explained(self, _today):
        self.client.post(self.url, {'step': 'confirm', 'kind': 'claim', 'order': self.claim.id, 'code': self.claim.pickup_code})
        response = self.client.post(self.url, {'step': 'find', 'code': self.claim.pickup_code})
        self.assertContains(response, 'already used', status_code=400)

    def test_unknown_code(self, _today):
        code = '000000' if self.claim.pickup_code != '000000' else '000001'
        response = self.client.post(self.url, {'step': 'find', 'code': code})
        self.assertContains(response, 'No paid order or donation claim', status_code=400)


class CreateOrganizationCommandTests(TestCase):
    def test_creates_and_updates(self):
        call_command('create_organization', 'Food@Shelter.org', 'Dhaka  Shelter', '--contact', 'Rahim',
                     '--password', 'secret-pw', stdout=open('/dev/null', 'w'))
        user = User.objects.get(email='food@shelter.org')
        self.assertEqual((user.role, user.full_name), (User.Role.ORGANIZATION, 'Dhaka Shelter'))
        self.assertTrue(user.check_password('secret-pw'))
        self.assertEqual(user.organization_profile.contact_person, 'Rahim')
        call_command('create_organization', 'food@shelter.org', 'Dhaka Shelter Trust', stdout=open('/dev/null', 'w'))
        user.refresh_from_db()
        self.assertEqual(user.full_name, 'Dhaka Shelter Trust')
        self.assertTrue(user.check_password('secret-pw'))
