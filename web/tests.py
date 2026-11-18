from datetime import date
from decimal import Decimal
from unittest import mock

from django.test import TestCase
from django.urls import reverse

from menu.models import DailyMenu, DailyMenuItem, MenuItem
from users.models import User

WEDNESDAY = date(2026, 11, 18)
TOMORROW = date(2026, 11, 19)


class LoginTests(TestCase):
    url = reverse('web:login')

    def setUp(self):
        self.admin = User.objects.create_user('nusrat@ulab.edu.bd', 'lentil-soup-42', full_name='Nusrat', role='admin')

    def test_page_renders(self):
        res = self.client.get(self.url)
        self.assertContains(res, 'Sign in')

    def test_success_goes_to_admin(self):
        res = self.client.post(self.url, {'email': ' NUSRAT@ulab.edu.bd ', 'password': 'lentil-soup-42'}, follow=True)
        self.assertRedirects(res, reverse('web:admin-home'))

    def test_wrong_password(self):
        res = self.client.post(self.url, {'email': 'nusrat@ulab.edu.bd', 'password': 'nope'})
        self.assertContains(res, 'Incorrect email or password.')

    def test_inactive_user(self):
        User.objects.filter(pk=self.admin.pk).update(is_active=False)
        res = self.client.post(self.url, {'email': 'nusrat@ulab.edu.bd', 'password': 'lentil-soup-42'})
        self.assertContains(res, 'Incorrect email or password.')

    def test_next_is_followed_only_when_local(self):
        data = {'email': 'nusrat@ulab.edu.bd', 'password': 'lentil-soup-42'}
        res = self.client.post(self.url, {**data, 'next': 'https://evil.example/'})
        self.assertRedirects(res, reverse('web:home'), target_status_code=302)

    def test_signed_in_users_skip_login(self):
        self.client.force_login(self.admin)
        self.assertRedirects(self.client.get(self.url), reverse('web:home'), target_status_code=302)


class AccessTests(TestCase):
    def test_guest_is_sent_to_login(self):
        res = self.client.get(reverse('web:admin-home'))
        self.assertRedirects(res, f"{reverse('web:login')}?next={reverse('web:admin-home')}")

    def test_student_cannot_open_admin(self):
        student = User.objects.create_user('s@ulab.edu.bd', 'x', full_name='S', role='student')
        self.client.force_login(student)
        self.assertRedirects(self.client.get(reverse('web:admin-home')), reverse('web:home'))
        self.assertContains(self.client.get(reverse('web:home')), 'Coming soon')

    def test_logout_requires_post(self):
        self.assertEqual(self.client.get(reverse('web:logout')).status_code, 405)


@mock.patch('menu.calendar.today', return_value=WEDNESDAY)
class WeeklyMenuTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('a@ulab.edu.bd', 'x', full_name='Demo Admin', role='admin')
        self.client.force_login(self.admin)
        self.biryani = MenuItem.objects.create(name='Chicken Biryani', price=Decimal('150'), category='lunch')

    def add(self, **fields):
        prefix = f'{TOMORROW:%Y%m%d}-lunch'
        data = {'cell': prefix, 'week': '0', f'{prefix}-date': TOMORROW.isoformat(), f'{prefix}-meal_type': 'lunch'}
        data.update({f'{prefix}-{k}': v for k, v in fields.items()})
        return self.client.post(reverse('web:add-item'), data)

    def test_week_renders(self, _):
        res = self.client.get(reverse('web:admin-home'))
        self.assertContains(res, 'Sun 15 Nov – Thu 19 Nov 2026')
        self.assertContains(res, 'Today')
        self.assertContains(res, 'Planning is open until <strong>Wednesday 25 Nov</strong>')
        # Only tomorrow (Thursday) is plannable this week: one Add dialog per meal.
        self.assertContains(res, 'command="show-modal"', count=2)

    def test_add_existing_dish(self, _):
        res = self.add(mode='existing', menu_item=self.biryani.id, quantity='40', price_override='')
        self.assertRedirects(res, f"{reverse('web:admin-home')}?week=0", fetch_redirect_response=False)
        entry = DailyMenuItem.objects.get()
        self.assertEqual((entry.available_quantity, entry.price_override), (40, None))
        page = self.client.get(res.url)
        self.assertContains(page, 'Added to lunch on Thursday, 19 November')
        self.assertContains(page, 'Draft')

    def test_add_new_dish(self, _):
        self.add(mode='new', name='Beef Tehari', price='140', category='lunch', quantity='20', price_override='120')
        entry = DailyMenuItem.objects.get()
        self.assertEqual(entry.menu_item.name, 'Beef Tehari')
        self.assertEqual(entry.price_override, Decimal('120'))

    def test_invalid_add_reopens_dialog_with_errors(self, _):
        res = self.add(mode='new', name='', price='abc', quantity='0')
        self.assertEqual(res.status_code, 400)
        self.assertContains(res, 'data-auto-open', status_code=400)
        for message in ['Enter a name', 'Enter a valid price', 'Must be at least 1']:
            self.assertContains(res, message, status_code=400)
        self.assertFalse(DailyMenuItem.objects.exists())

    def test_service_errors_show_in_dialog(self, _):
        self.add(mode='existing', menu_item=self.biryani.id, quantity='40')
        res = self.add(mode='existing', menu_item=self.biryani.id, quantity='40')
        self.assertContains(res, 'already added', status_code=400)  # option is now disabled

    def test_publish_and_remove(self, _):
        self.add(mode='existing', menu_item=self.biryani.id, quantity='40')
        entry = DailyMenuItem.objects.get()
        menu = entry.daily_menu

        res = self.client.post(reverse('web:publish-menu', args=[menu.id]), {'week': '0'}, follow=True)
        self.assertContains(res, 'Lunch on Thursday, 19 November is now visible to students')
        menu.refresh_from_db()
        self.assertTrue(menu.is_published)

        res = self.client.post(reverse('web:remove-item', args=[entry.id]), {'week': '0'}, follow=True)
        self.assertContains(res, 'Items cannot be removed from a published menu.')
        self.assertTrue(DailyMenuItem.objects.exists())

    def test_remove_draft_item(self, _):
        self.add(mode='existing', menu_item=self.biryani.id, quantity='40')
        entry = DailyMenuItem.objects.get()
        self.client.post(reverse('web:remove-item', args=[entry.id]), {'week': '0'})
        self.assertFalse(DailyMenuItem.objects.exists())

    def test_publish_empty_menu(self, _):
        menu = DailyMenu.objects.create(date=TOMORROW, meal_type='lunch')
        res = self.client.post(reverse('web:publish-menu', args=[menu.id]), {'week': '0'}, follow=True)
        self.assertContains(res, 'Add at least one item before publishing.')

    def test_week_navigation(self, _):
        res = self.client.get(reverse('web:admin-home'), {'week': '1'})
        self.assertContains(res, 'Sun 22 Nov – Thu 26 Nov 2026')


class ThemeTests(TestCase):
    def setUp(self):
        admin = User.objects.create_user('t@ulab.edu.bd', 'x', full_name='Theme Admin', role='admin')
        self.client.force_login(admin)

    def test_follows_device_by_default(self):
        res = self.client.get(reverse('web:admin-home'))
        self.assertContains(res, '<html lang="en">')
        self.assertContains(res, 'value="system" aria-pressed="true"')

    def test_choice_is_saved_and_rendered(self):
        res = self.client.post(reverse('web:set-theme'), {'theme': 'dark', 'next': '/web/admin/?week=1'})
        self.assertRedirects(res, '/web/admin/?week=1', fetch_redirect_response=False)
        self.assertEqual(res.cookies['digicafe_theme'].value, 'dark')
        page = self.client.get(reverse('web:admin-home'))
        self.assertContains(page, '<html lang="en" data-theme="dark">')
        self.assertContains(page, 'value="dark" aria-pressed="true"')

    def test_login_page_uses_the_choice_too(self):
        self.client.logout()
        self.client.cookies['digicafe_theme'] = 'light'
        self.assertContains(self.client.get(reverse('web:login')), 'data-theme="light"')

    def test_rejects_unknown_theme_and_foreign_next(self):
        res = self.client.post(reverse('web:set-theme'), {'theme': 'neon', 'next': 'https://evil.example/'})
        self.assertRedirects(res, reverse('web:home'), fetch_redirect_response=False)
        self.assertNotIn('digicafe_theme', res.cookies)
        self.client.cookies['digicafe_theme'] = 'neon'
        self.assertContains(self.client.get(reverse('web:admin-home')), '<html lang="en">')
