from datetime import date
from decimal import Decimal
from unittest import mock

from django.test import TestCase
from django.urls import reverse

from menu.models import DailyMenu, DailyMenuItem, MenuItem
from reservations.models import Reservation
from users.models import EnrolledStudent, StudentProfile, User
from users.services import set_up_student_account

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
        self.assertRedirects(self.client.get(reverse('web:admin-home')), reverse('web:home'), target_status_code=302)
        # No student profile yet: the portal explains instead of crashing.
        res = self.client.get(reverse('web:home'), follow=True)
        self.assertContains(res, "Your student profile isn't set up", status_code=403)

    def test_organization_sees_coming_soon(self):
        org = User.objects.create_user('o@ngo.org', 'x', full_name='O', role='organization')
        self.client.force_login(org)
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
        res = self.add(menu_item=self.biryani.id, quantity='40', price_override='')
        self.assertRedirects(res, f"{reverse('web:admin-home')}?week=0", fetch_redirect_response=False)
        entry = DailyMenuItem.objects.get()
        self.assertEqual((entry.available_quantity, entry.price_override), (40, None))
        page = self.client.get(res.url)
        self.assertContains(page, 'Added to lunch on Thursday, 19 November')
        self.assertContains(page, 'Draft')

    def test_add_with_price_for_the_day(self, _):
        self.add(menu_item=self.biryani.id, quantity='20', price_override='120')
        entry = DailyMenuItem.objects.get()
        self.assertEqual((entry.menu_item, entry.price_override), (self.biryani, Decimal('120')))

    def test_dialog_has_no_new_dish_fields(self, _):
        res = self.client.get(reverse('web:admin-home'))
        self.assertNotContains(res, 'New item')
        self.assertContains(res, 'Add it on the Dishes page')
        self.assertContains(res, 'data-price="৳150"')

    def test_invalid_add_reopens_dialog_with_errors(self, _):
        res = self.add(menu_item='', price_override='abc', quantity='0')
        self.assertEqual(res.status_code, 400)
        self.assertContains(res, 'data-auto-open', status_code=400)
        for message in ['Choose a dish', 'Enter a valid price', 'Must be at least 1']:
            self.assertContains(res, message, status_code=400)
        self.assertFalse(DailyMenuItem.objects.exists())

    def test_service_errors_show_in_dialog(self, _):
        self.add(menu_item=self.biryani.id, quantity='40')
        res = self.add(menu_item=self.biryani.id, quantity='40')
        self.assertContains(res, 'already added', status_code=400)  # option is now disabled

    def test_publish_and_remove(self, _):
        self.add(menu_item=self.biryani.id, quantity='40')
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
        self.add(menu_item=self.biryani.id, quantity='40')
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


class StudentLoginTests(TestCase):
    url = reverse('web:student-login')

    def setUp(self):
        EnrolledStudent.objects.create(student_id='243014129', full_name='Muhammad Musa Kazem')

    def post(self, **data):
        return self.client.post(self.url, data)

    def test_guests_land_on_student_sign_in(self):
        self.assertRedirects(self.client.get(reverse('web:home')), self.url)
        res = self.client.get(reverse('web:student-menu'))
        self.assertRedirects(res, f"{self.url}?next={reverse('web:student-menu')}")

    def test_id_must_be_on_the_roster_and_well_formed(self):
        self.assertContains(self.post(student_id='12345'), 'Enter your 9-digit student ID')
        self.assertContains(self.post(student_id='245014129'), '9-digit')  # semester 5 doesn't exist
        self.assertContains(self.post(student_id='243014999'), 'find student ID 243014999')

    def test_first_sign_in_sets_password(self):
        res = self.post(student_id=' 243 014 129 ', step='id')
        self.assertContains(res, 'Welcome, Muhammad Musa Kazem')
        self.assertContains(res, 'Choose a password')
        self.assertFalse(User.objects.exists())

        res = self.post(student_id='243014129', step='set_password', password='lentil-soup-42', password_confirm='nope')
        self.assertContains(res, 'match')
        self.assertContains(self.post(student_id='243014129', step='set_password', password='', password_confirm=''),
                            'Choose a password')

        res = self.post(student_id='243014129', step='set_password', password='lentil-soup-42', password_confirm='lentil-soup-42')
        self.assertRedirects(res, reverse('web:student-menu'))
        user = User.objects.get()
        self.assertEqual((user.full_name, user.role, user.email), ('Muhammad Musa Kazem', 'student', None))
        self.assertEqual(user.student_profile.student_id, '243014129')
        page = self.client.get(reverse('web:student-menu'))
        self.assertContains(page, 'Student ID 243014129')  # account menu, instead of an email
        self.assertNotContains(page, 'None')

    def test_later_sign_ins_use_the_password(self):
        user = set_up_student_account(EnrolledStudent.objects.get(), 'lentil-soup-42')
        res = self.post(student_id='243014129', step='id')
        self.assertContains(res, 'Welcome back')
        self.assertNotContains(res, 'Confirm password')
        self.assertContains(self.post(student_id='243014129', step='password', password='wrong'), 'Incorrect password.')
        res = self.post(student_id='243014129', step='password', password='lentil-soup-42')
        self.assertRedirects(res, reverse('web:student-menu'))
        self.assertEqual(int(self.client.session['_auth_user_id']), user.pk)

    def test_cannot_reset_an_existing_password_by_replaying_the_first_step(self):
        set_up_student_account(EnrolledStudent.objects.get(), 'lentil-soup-42')
        res = self.post(student_id='243014129', step='set_password', password='hijack-pass-99', password_confirm='hijack-pass-99')
        self.assertContains(res, 'Welcome back')
        self.assertTrue(User.objects.get().check_password('lentil-soup-42'))

    def test_next_is_followed(self):
        set_up_student_account(EnrolledStudent.objects.get(), 'lentil-soup-42')
        res = self.post(student_id='243014129', step='password', password='lentil-soup-42', next='/web/student/reservations/')
        self.assertRedirects(res, '/web/student/reservations/')

    def test_logout_returns_students_to_student_sign_in(self):
        user = set_up_student_account(EnrolledStudent.objects.get(), 'lentil-soup-42')
        self.client.force_login(user, backend='users.backends.StudentIdBackend')
        self.assertRedirects(self.client.post(reverse('web:logout')), self.url)

    def test_admin_email_login_is_unchanged(self):
        User.objects.create_user('admin@ulab.edu.bd', 'admin-pass-42', full_name='Admin', role='admin')
        res = self.client.post(reverse('web:login'), {'email': 'admin@ulab.edu.bd', 'password': 'admin-pass-42'}, follow=True)
        self.assertRedirects(res, reverse('web:admin-home'))
        # Student IDs don't work on the staff (email) form.
        self.client.logout()
        set_up_student_account(EnrolledStudent.objects.get(), 'lentil-soup-42')
        res = self.client.post(reverse('web:login'), {'email': '243014129', 'password': 'lentil-soup-42'})
        self.assertFalse(res.wsgi_request.user.is_authenticated)


@mock.patch('menu.calendar.today', return_value=WEDNESDAY)
class StudentPortalTests(TestCase):
    def setUp(self):
        user = User.objects.create_user('s@ulab.edu.bd', 'pw-lentil-42', full_name='Rafi Ahmed', role='student')
        self.student = StudentProfile.objects.create(user=user, student_id='S-1', phone='01700000000')
        self.client.force_login(user)
        biryani = MenuItem.objects.create(name='Chicken Biryani', price=Decimal('150'), category='lunch')
        paratha = MenuItem.objects.create(name='Paratha with Dal', price=Decimal('40'), category='breakfast')
        self.lunch = DailyMenu.objects.create(date=TOMORROW, meal_type='lunch', is_published=True)
        self.entry = DailyMenuItem.objects.create(daily_menu=self.lunch, menu_item=biryani, available_quantity=10)
        draft = DailyMenu.objects.create(date=TOMORROW, meal_type='breakfast', is_published=False)
        DailyMenuItem.objects.create(daily_menu=draft, menu_item=paratha, available_quantity=10)


    def test_menu_shows_published_meals_only(self, _):
        res = self.client.get(reverse('web:student-menu'))
        self.assertContains(res, 'Chicken Biryani')
        self.assertNotContains(res, 'Paratha with Dal')  # breakfast is still a draft
        self.assertContains(res, 'not published')
        self.assertContains(res, '10 plates left')

    def test_admin_cannot_open_student_portal(self, _):
        admin = User.objects.create_user('a@ulab.edu.bd', 'x', full_name='A', role='admin')
        self.client.force_login(admin)
        self.assertRedirects(self.client.get(reverse('web:student-menu')), reverse('web:home'), target_status_code=302)

    def test_reserve(self, _):
        res = self.client.post(reverse('web:reserve'), {
            'daily_menu_item': self.entry.id, 'quantity': '2', 'donation_amount': '', 'date': TOMORROW.isoformat(), 'meal': 'lunch',
        })
        self.assertRedirects(res, f"{reverse('web:student-menu')}?date=2026-11-19&meal=lunch", fetch_redirect_response=False)
        r = Reservation.objects.get()
        self.assertEqual((r.student, r.quantity, r.status), (self.student, 2, 'pending'))
        page = self.client.get(res.url)
        self.assertContains(page, 'Reserved 2 × Chicken Biryani for lunch on Thursday, 19 November.')
        self.assertContains(page, '8 plates left')

    def test_reserve_errors_reopen_dialog(self, _):
        res = self.client.post(reverse('web:reserve'), {
            'daily_menu_item': self.entry.id, 'quantity': '11', 'date': TOMORROW.isoformat(), 'meal': 'lunch',
        })
        self.assertContains(res, 'data-auto-open', status_code=400)
        self.assertContains(res, 'up to 5 plates', status_code=400)
        DailyMenuItem.objects.filter(pk=self.entry.pk).update(available_quantity=1)
        res = self.client.post(reverse('web:reserve'), {
            'daily_menu_item': self.entry.id, 'quantity': '2', 'date': TOMORROW.isoformat(), 'meal': 'lunch',
        })
        self.assertContains(res, 'Only 1 plates of Chicken Biryani are left.', status_code=400)
        self.assertFalse(Reservation.objects.exists())

    def test_reservations_page_and_cancel(self, _):
        self.client.post(reverse('web:reserve'), {'daily_menu_item': self.entry.id, 'quantity': '1'})
        r = Reservation.objects.get()
        page = self.client.get(reverse('web:student-reservations'))
        self.assertContains(page, '1 × Chicken Biryani')
        self.assertContains(page, 'Waiting for payment')
        res = self.client.post(reverse('web:cancel-reservation', args=[r.id]), follow=True)
        self.assertContains(res, 'Cancelled Chicken Biryani on Thursday, 19 November.')
        self.assertContains(res, 'Past and cancelled')
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.available_quantity, 10)


class SimpleStudentPasswordTests(TestCase):
    def test_any_matching_password_is_accepted(self):
        EnrolledStudent.objects.create(student_id='243014129', full_name='Muhammad Musa Kazem')
        for i, password in enumerate(['1234', '12345678', 'musa', 'a']):
            if i:
                User.objects.all().delete()
                StudentProfile.objects.all().delete()
                self.client.logout()
            res = self.client.post(reverse('web:student-login'), {
                'student_id': '243014129', 'step': 'set_password', 'password': password, 'password_confirm': password,
            })
            self.assertRedirects(res, reverse('web:student-menu'), msg_prefix=password)
            self.assertTrue(User.objects.get().check_password(password))


class DishesPageTests(TestCase):
    url = reverse('web:admin-dishes')

    def setUp(self):
        self.admin = User.objects.create_user('a@ulab.edu.bd', 'x', full_name='A', role='admin')
        self.client.force_login(self.admin)
        MenuItem.objects.create(name='Chicken Biryani', price=Decimal('150'), category='lunch')
        MenuItem.objects.create(name='Paratha with Dal', price=Decimal('40'), category='breakfast')
        MenuItem.objects.create(name='Old Dish', price=Decimal('10'), category='lunch', is_available=False)

    def test_lists_available_dishes_with_breakfast_and_lunch_tabs(self):
        res = self.client.get(self.url)
        content = res.content.decode()
        self.assertContains(res, 'Chicken Biryani')
        self.assertContains(res, '৳150')
        self.assertNotContains(res, 'Old Dish')
        for label in ['Breakfast', 'Lunch']:
            self.assertRegex(content, rf'{label} <span class="catalog-filter-count">1</span>')
        self.assertNotIn('All <span', content)
        self.assertRegex(content, r'value="breakfast" checked')  # opens on Breakfast

    def test_add_dish(self):
        res = self.client.post(self.url, {'name': '  Beef   Kala Bhuna ', 'category': 'lunch', 'price': '160'})
        dish = MenuItem.objects.get(name='Beef Kala Bhuna')
        self.assertRedirects(res, f'{self.url}?added={dish.id}', fetch_redirect_response=False)
        self.assertEqual((dish.price, dish.category, dish.created_by), (Decimal('160'), 'lunch', self.admin))
        page = self.client.get(res.url)
        self.assertContains(page, 'Added Beef Kala Bhuna to the catalog')
        self.assertContains(page, 'is-new')
        self.assertRegex(page.content.decode(), r'name="dish-filter" value="lunch" checked')  # opens on its tab

    def test_validation(self):
        res = self.client.post(self.url, {'name': 'chicken biryani', 'category': 'lunch', 'price': '0'})
        self.assertEqual(res.status_code, 400)
        self.assertContains(res, 'already in the catalog', status_code=400)
        self.assertContains(res, 'Enter a valid price', status_code=400)
        res = self.client.post(self.url, {'name': '', 'price': ''})
        for message in ['Enter the dish name', 'Choose breakfast or lunch', 'Enter a price']:
            self.assertContains(res, message, status_code=400)
        res = self.client.post(self.url, {'name': 'Milk Tea', 'category': 'snack', 'price': '15'})
        self.assertContains(res, 'Choose breakfast or lunch', status_code=400)
        self.assertEqual(MenuItem.objects.count(), 3)

    def test_new_dish_appears_in_its_meal_in_add_dialog(self):
        with mock.patch('menu.calendar.today', return_value=WEDNESDAY):
            self.client.post(self.url, {'name': 'Beef Kala Bhuna', 'category': 'lunch', 'price': '160'})
            res = self.client.get(reverse('web:admin-home'))
        content = res.content.decode()
        self.assertIn('<span class="opt-name">Beef Kala Bhuna</span>', content)
        self.assertNotIn('Other dishes', content)  # groups are named after the meals

    def test_admins_only(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)
