from datetime import date, timedelta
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

    def test_organization_goes_to_its_portal(self):
        org = User.objects.create_user('o@ngo.org', 'x', full_name='O', role='organization')
        self.client.force_login(org)
        self.assertRedirects(self.client.get(reverse('web:home')), reverse('web:org-menu'))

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


def image_upload(name='photo.png', fmt='PNG', size=(40, 30)):
    from io import BytesIO

    from django.core.files.uploadedfile import SimpleUploadedFile
    from PIL import Image

    buf = BytesIO()
    Image.new('RGB', size, (200, 120, 40)).save(buf, fmt)
    return SimpleUploadedFile(name, buf.getvalue(), content_type=f'image/{fmt.lower()}')


class DishPhotoTests(TestCase):
    url = reverse('web:admin-dishes')

    def setUp(self):
        import shutil
        import tempfile

        from django.test import override_settings

        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, ignore_errors=True)
        settings_patch = override_settings(MEDIA_ROOT=media)
        settings_patch.enable()
        self.addCleanup(settings_patch.disable)
        self.admin = User.objects.create_user('a@ulab.edu.bd', 'x', full_name='A', role='admin')
        self.client.force_login(self.admin)

    def post(self, **extra):
        return self.client.post(self.url, {'name': 'Beef Kala Bhuna', 'category': 'lunch', 'price': '160', **extra})

    def test_form_shows_library_and_upload(self):
        res = self.client.get(self.url)
        self.assertContains(res, 'enctype="multipart/form-data"')
        self.assertContains(res, '/static/menu/dishes/chicken-biryani.jpg')
        self.assertContains(res, 'type="file"')
        self.assertRegex(res.content.decode(), r'name="stock_photo" value="" checked')  # no photo by default

    def test_no_photo(self):
        self.post()
        self.assertFalse(MenuItem.objects.get().image)

    def test_pick_from_library(self):
        self.post(stock_photo='beef-tehari')
        image = MenuItem.objects.get().image
        self.assertRegex(image.name, r'^dishes/beef-kala-bhuna-[0-9a-f]{8}\.jpg$')
        with image.open('rb') as fh:
            self.assertEqual(fh.read(3), b'\xff\xd8\xff')  # a real JPEG copied from the library

    def test_upload_wins_over_library(self):
        self.post(stock_photo='beef-tehari', photo=image_upload())
        dish = MenuItem.objects.get()
        self.assertRegex(dish.image.name, r'^dishes/beef-kala-bhuna-[0-9a-f]{8}\.jpg$')
        self.assertEqual((dish.image_credit, dish.image_source_url), ('', ''))  # uploads need no credit

    def test_library_photo_records_its_credit(self):
        self.post(stock_photo='beef-tehari')
        dish = MenuItem.objects.get()
        self.assertEqual(dish.image_credit, 'Photo: Miansari66, CC0, via Wikimedia Commons')
        self.assertTrue(dish.image_source_url.startswith('https://commons.wikimedia.org/'))

    def test_uploads_are_scaled_down_to_jpeg(self):
        from PIL import Image

        self.post(photo=image_upload('big.png', 'PNG', size=(3000, 1500)))
        with MenuItem.objects.get().image.open('rb') as fh, Image.open(fh) as im:
            self.assertEqual((im.format, im.size), ('JPEG', (1200, 600)))

    def test_rejects_non_images_and_unknown_library_photos(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        res = self.post(photo=SimpleUploadedFile('menu.png', b'not an image', content_type='image/png'))
        self.assertContains(res, 'Upload a JPEG, PNG or WebP image', status_code=400)
        res = self.post(photo=image_upload('anim.gif', 'GIF'))
        self.assertContains(res, 'Upload a JPEG, PNG or WebP image', status_code=400)
        res = self.post(stock_photo='../../settings')
        self.assertContains(res, 'Choose a photo from the library', status_code=400)
        self.assertFalse(MenuItem.objects.exists())

    def test_rejects_large_uploads(self):
        with mock.patch('web.forms.MAX_PHOTO_BYTES', 10):
            res = self.post(photo=image_upload())
        self.assertContains(res, 'up to 5 MB', status_code=400)


@mock.patch('menu.calendar.today', return_value=WEDNESDAY)
class StudentMenuPhotoTests(TestCase):
    def setUp(self):
        import shutil
        import tempfile

        from django.test import override_settings

        from menu.services import attach_stock_photo

        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, ignore_errors=True)
        patch = override_settings(MEDIA_ROOT=media)
        patch.enable()
        self.addCleanup(patch.disable)

        user = User.objects.create_user('s@ulab.edu.bd', 'x', full_name='Rafi Ahmed', role='student')
        StudentProfile.objects.create(user=user, student_id='S-1')
        self.client.force_login(user)
        lunch = DailyMenu.objects.create(date=TOMORROW, meal_type='lunch', is_published=True)
        self.tehari = MenuItem.objects.create(name='Beef Tehari', price=Decimal('140'), category='lunch')
        attach_stock_photo(self.tehari, 'beef-tehari')
        plain = MenuItem.objects.create(name='Mystery Stew', price=Decimal('90'), category='lunch')
        DailyMenuItem.objects.create(daily_menu=lunch, menu_item=self.tehari, available_quantity=10)
        DailyMenuItem.objects.create(daily_menu=lunch, menu_item=plain, available_quantity=0)

    def test_cards_show_photo_or_placeholder_and_credits_below(self, _):
        res = self.client.get(reverse('web:student-menu'))
        content = res.content.decode()
        self.assertIn(f'<img src="{self.tehari.image.url}"', content)
        self.assertNotContains(res, 'dish-card-credit')  # no caption on the photo itself
        self.assertContains(res, 'Photo credits')  # credits are listed once, under the dishes
        self.assertContains(res, 'Beef Tehari: <a class="link" href="' + self.tehari.image_source_url)
        self.assertContains(res, 'Photo: Miansari66, CC0, via Wikimedia Commons')
        self.assertContains(res, 'dish-card-placeholder', count=1)  # Mystery Stew has no photo
        self.assertContains(res, 'dish-card-flag">Sold out', count=1)


@mock.patch('menu.calendar.today', return_value=WEDNESDAY)
class StudentProfileTests(TestCase):
    url = reverse('web:student-profile')

    def setUp(self):
        user = User.objects.create_user(None, 'x', full_name='Rafi Ahmed', role='student')
        self.student = StudentProfile.objects.create(user=user, student_id='243014129', department='CSE', semester=3)
        self.client.force_login(user)
        self.biryani = MenuItem.objects.create(name='Chicken Biryani', price=Decimal('150'), category='lunch', calories=750)
        self.paratha = MenuItem.objects.create(name='Paratha with Dal', price=Decimal('40'), category='breakfast', calories=450)

    def book(self, item, day, meal, qty=1, status='paid'):
        menu, _ = DailyMenu.objects.get_or_create(date=day, meal_type=meal, defaults={'is_published': True})
        entry, _ = DailyMenuItem.objects.get_or_create(daily_menu=menu, menu_item=item, defaults={'available_quantity': 10})
        return Reservation.objects.create(student=self.student, daily_menu_item=entry, quantity=qty,
                                          total_amount=item.price * qty, status=status, reservation_date=day)

    def test_shows_details_and_todays_intake(self, _):
        self.book(self.paratha, WEDNESDAY, 'breakfast', qty=2)
        self.book(self.biryani, WEDNESDAY, 'lunch')
        self.book(self.biryani, WEDNESDAY, 'lunch', status='pending')  # not paid: not counted
        res = self.client.get(self.url)
        self.assertContains(res, '243014129')
        self.assertContains(res, 'CSE')
        self.assertContains(res, '<p class="stat-value">1,650 kcal</p>', html=False)
        self.assertContains(res, '<li class="bar-col', count=7)  # the last 7 cafeteria days
        self.assertContains(res, 'aria-current="page">Profile</a>')

    def test_average_is_over_days_with_meals(self, _):
        self.book(self.biryani, WEDNESDAY, 'lunch')
        self.book(self.paratha, WEDNESDAY - timedelta(days=1), 'breakfast')
        res = self.client.get(self.url)
        self.assertContains(res, '<p class="stat-value">600 kcal</p>', html=False)
        self.assertContains(res, 'On the 2 days you ate at the cafeteria')

    def test_pie_splits_calories_between_breakfast_and_lunch(self, _):
        # 900 kcal of breakfast (2 parathas) and 750 + 750 of lunch over the window: 900 / 2,400.
        self.book(self.paratha, WEDNESDAY, 'breakfast', qty=2)
        self.book(self.biryani, WEDNESDAY, 'lunch')
        self.book(self.biryani, WEDNESDAY - timedelta(days=1), 'lunch')
        self.book(self.biryani, WEDNESDAY, 'lunch', status='pending')  # not paid: not counted
        res = self.client.get(self.url)
        split = res.context['meal_split']
        self.assertEqual(split['total'], 2400)
        self.assertEqual([(s['meal'], s['kcal'], s['pct']) for s in split['slices']],
                         [('breakfast', 900, 38), ('lunch', 1500, 62)])
        self.assertContains(res, 'class="pie-slice pie-slice-breakfast"')
        self.assertContains(res, 'Breakfast: 38%, 900 kcal')

    def test_pie_with_one_meal_is_a_whole_circle(self, _):
        self.book(self.biryani, WEDNESDAY, 'lunch')
        split = self.client.get(self.url).context['meal_split']
        self.assertEqual([(s['meal'], s['pct']) for s in split['slices']], [('lunch', 100)])
        self.assertTrue(split['slices'][0]['path'].startswith('M 50 2 A'))

    def test_pie_without_meals_shows_a_message(self, _):
        res = self.client.get(self.url)
        self.assertNotContains(res, 'class="pie"')
        self.assertContains(res, 'No paid meals with a calorie figure in the last 30 days.')

    def test_upcoming_paid_meals_are_listed_separately(self, _):
        self.book(self.biryani, TOMORROW, 'lunch')
        self.book(self.paratha, TOMORROW, 'breakfast', status='pending')
        res = self.client.get(self.url)
        self.assertContains(res, '<p class="stat-value">0 kcal</p>', html=False)  # today
        self.assertContains(res, '<p class="stat-value">750 kcal</p>', html=False)  # coming up

    def test_set_and_clear_daily_limit(self, _):
        self.book(self.biryani, WEDNESDAY, 'lunch')
        res = self.client.post(self.url, {'daily_calorie_limit': '2000'}, follow=True)
        self.assertContains(res, 'Daily limit set to 2,000 kcal.')
        self.assertContains(res, '1,250 kcal left before your 2,000 kcal limit')
        self.assertContains(res, 'Limit 2,000 kcal')
        res = self.client.post(self.url, {'daily_calorie_limit': ''}, follow=True)
        self.assertContains(res, 'Daily limit removed.')
        self.student.refresh_from_db()
        self.assertIsNone(self.student.daily_calorie_limit)

    def test_over_limit_and_validation(self, _):
        self.student.daily_calorie_limit = 800
        self.student.save()
        self.book(self.biryani, WEDNESDAY, 'lunch', qty=2)
        res = self.client.get(self.url)
        self.assertContains(res, '700 kcal over your 800 kcal limit')
        self.assertContains(res, 'meter is-over')
        res = self.client.post(self.url, {'daily_calorie_limit': '100'})
        self.assertContains(res, 'Enter at least 800 kcal', status_code=400)
        self.student.refresh_from_db()
        self.assertEqual(self.student.daily_calorie_limit, 800)

    def test_menu_cards_and_reserve_dialog_show_calories(self, _):
        menu = DailyMenu.objects.create(date=TOMORROW, meal_type='lunch', is_published=True)
        DailyMenuItem.objects.create(daily_menu=menu, menu_item=self.biryani, available_quantity=10)
        res = self.client.get(reverse('web:student-menu'))
        self.assertContains(res, 'dish-card-kcal')
        self.assertContains(res, '৳150 a plate · ~750 kcal')


class DishCaloriesAdminTests(TestCase):
    url = reverse('web:admin-dishes')

    def setUp(self):
        self.client.force_login(User.objects.create_user('a@ulab.edu.bd', 'x', full_name='A', role='admin'))

    def test_add_dish_with_and_without_calories(self):
        self.client.post(self.url, {'name': 'Beef Kala Bhuna', 'category': 'lunch', 'price': '160', 'calories': '820'})
        self.client.post(self.url, {'name': 'Dim Bhuna', 'category': 'lunch', 'price': '60', 'calories': ''})
        self.assertEqual(MenuItem.objects.get(name='Beef Kala Bhuna').calories, 820)
        self.assertIsNone(MenuItem.objects.get(name='Dim Bhuna').calories)
        self.assertContains(self.client.get(self.url), '<span class="catalog-kcal">820 kcal</span>')

    def test_rejects_bad_calories(self):
        res = self.client.post(self.url, {'name': 'Dim Bhuna', 'category': 'lunch', 'price': '60', 'calories': '-5'})
        self.assertContains(res, 'Enter a whole number of kcal', status_code=400)
        self.assertFalse(MenuItem.objects.exists())


@mock.patch('menu.calendar.today', return_value=WEDNESDAY)
class NotificationTrayTests(TestCase):
    def setUp(self):
        user = User.objects.create_user(None, 'x', full_name='Rafi Ahmed', role='student')
        self.student = StudentProfile.objects.create(user=user, student_id='243014129', daily_calorie_limit=1000)
        self.client.force_login(user)
        self.biryani = MenuItem.objects.create(name='Chicken Biryani', price=Decimal('150'), category='lunch', calories=750)
        self.paratha = MenuItem.objects.create(name='Paratha with Dal', price=Decimal('40'), category='breakfast', calories=450)

    def book(self, item, day, meal, qty=1, status='paid'):
        menu, _ = DailyMenu.objects.get_or_create(date=day, meal_type=meal, defaults={'is_published': True})
        entry, _ = DailyMenuItem.objects.get_or_create(daily_menu=menu, menu_item=item, defaults={'available_quantity': 10})
        return Reservation.objects.create(student=self.student, daily_menu_item=entry, quantity=qty,
                                          total_amount=item.price * qty, status=status, reservation_date=day)

    def tray(self):
        return self.client.get(reverse('web:student-menu'))

    def test_empty_tray(self, _):
        res = self.tray()
        self.assertContains(res, 'class="notif-tray"')
        self.assertContains(res, 'aria-label="Notifications"')
        self.assertContains(res, "You're all caught up")

    def test_admins_have_no_tray(self, _):
        self.client.force_login(User.objects.create_user('a@ulab.edu.bd', 'x', full_name='A', role='admin'))
        self.assertNotContains(self.client.get(reverse('web:admin-dishes')), 'notif-tray')

    def test_crossing_the_limit_notifies_once_per_day(self, _):
        self.book(self.paratha, WEDNESDAY, 'breakfast')
        self.assertContains(self.tray(), "You're all caught up")  # 450 of 1,000
        self.book(self.biryani, WEDNESDAY, 'lunch')
        res = self.tray()
        self.assertContains(res, 'Notifications, 1 unread')
        self.assertContains(res, 'Over your calorie limit today')
        self.assertContains(res, 'Your paid meals today come to 1,200 kcal, 200 kcal more than your 1,000 kcal limit.')
        self.tray()
        self.assertEqual(self.student.user.notifications.count(), 1)

    def test_pending_reservation_notifies_until_paid(self, _):
        r = self.book(self.biryani, TOMORROW, 'lunch', qty=2, status='pending')
        res = self.tray()
        self.assertContains(res, 'Pay for Chicken Biryani')
        self.assertContains(res, '2 plates for lunch tomorrow. ৳300 is waiting for payment with bKash.')
        Reservation.objects.filter(pk=r.pk).update(status='paid')
        res = self.tray()
        self.assertNotContains(res, 'Pay for Chicken Biryani')
        # Paying put 1,500 kcal on tomorrow, which is over the limit.
        self.assertContains(res, 'Over your calorie limit tomorrow')

    def test_raising_the_limit_clears_the_warning_but_past_days_stay(self, _):
        from notifications.models import Notification

        self.book(self.biryani, WEDNESDAY, 'lunch', qty=2)
        self.tray()
        Notification.objects.create(user=self.student.user, kind='calorie_limit', key='calorie_limit:2026-11-10',
                                    title='Over your calorie limit on Tue 10 Nov')
        self.student.daily_calorie_limit = 2000
        self.student.save()
        res = self.tray()
        self.assertNotContains(res, 'Over your calorie limit today')
        self.assertContains(res, 'Over your calorie limit on Tue 10 Nov')

    def test_open_marks_read_and_goes_to_the_page(self, _):
        self.book(self.biryani, TOMORROW, 'lunch', status='pending')
        self.tray()
        note = self.student.user.notifications.get()
        res = self.client.post(reverse('web:open-notification', args=[note.id]), {'next': '/web/student/'})
        self.assertRedirects(res, reverse('web:student-reservations'), fetch_redirect_response=False)
        note.refresh_from_db()
        self.assertTrue(note.is_read)
        self.assertContains(self.tray(), 'aria-label="Notifications"')  # no unread count any more

    def test_mark_all_read_and_other_users_notifications(self, _):
        self.book(self.biryani, TOMORROW, 'lunch', status='pending')
        self.book(self.paratha, TOMORROW, 'breakfast', status='pending')
        self.tray()
        res = self.client.post(reverse('web:read-all-notifications'), {'next': '/web/student/profile/'})
        self.assertRedirects(res, '/web/student/profile/', fetch_redirect_response=False)
        self.assertFalse(self.student.user.notifications.filter(read_at__isnull=True).exists())

        other = User.objects.create_user(None, 'x', full_name='Other', role='student')
        StudentProfile.objects.create(user=other, student_id='243014130')
        self.client.force_login(other)
        note = self.student.user.notifications.first()
        res = self.client.post(reverse('web:open-notification', args=[note.id]))
        self.assertRedirects(res, reverse('web:student-menu'), fetch_redirect_response=False)


@mock.patch('menu.calendar.today', return_value=WEDNESDAY)
class PastReservationsPaginationTests(TestCase):
    url = reverse('web:student-reservations')

    def setUp(self):
        user = User.objects.create_user(None, 'x', full_name='Rafi Ahmed', role='student')
        self.student = StudentProfile.objects.create(user=user, student_id='243014129')
        self.client.force_login(user)
        dish = MenuItem.objects.create(name='Chicken Biryani', price=Decimal('150'), category='lunch')
        # 23 past meals (one a day, 1-23 days ago) and one upcoming one.
        for days_ago in range(-1, 24):
            if days_ago == 0:
                continue
            day = WEDNESDAY - timedelta(days=days_ago)
            menu = DailyMenu.objects.create(date=day, meal_type='lunch', is_published=True)
            entry = DailyMenuItem.objects.create(daily_menu=menu, menu_item=dish, available_quantity=10)
            Reservation.objects.create(student=self.student, daily_menu_item=entry, total_amount=dish.price,
                                       status='paid' if days_ago < 0 else 'completed', reservation_date=day)

    def test_pages_of_ten_newest_first(self, _):
        res = self.client.get(self.url)
        self.assertEqual(len(res.context['upcoming']), 1)
        self.assertEqual([row['r'].reservation_date for row in res.context['past']][:2],
                         [WEDNESDAY - timedelta(days=1), WEDNESDAY - timedelta(days=2)])
        self.assertEqual(len(res.context['past']), 10)
        self.assertContains(res, '1–10 of 23')
        self.assertContains(res, 'href="?page=2#past" rel="next"')

        res = self.client.get(self.url, {'page': 3})
        self.assertEqual(len(res.context['past']), 3)
        self.assertContains(res, '21–23 of 23')
        self.assertContains(res, 'href="?page=2#past" rel="prev"')
        self.assertEqual(len(res.context['upcoming']), 1)  # upcoming isn't paginated

    def test_bad_page_numbers_fall_back(self, _):
        self.assertContains(self.client.get(self.url, {'page': 'abc'}), '1–10 of 23')
        self.assertContains(self.client.get(self.url, {'page': 99}), '21–23 of 23')

    def test_no_pager_when_one_page(self, _):
        Reservation.objects.filter(reservation_date__lt=WEDNESDAY - timedelta(days=5)).delete()
        self.assertNotContains(self.client.get(self.url), 'class="pagination"')


@mock.patch('menu.calendar.today', return_value=WEDNESDAY)
class AccountsPageTests(TestCase):
    url = reverse('web:admin-accounts')

    def setUp(self):
        self.client.force_login(User.objects.create_user('a@ulab.edu.bd', 'x', full_name='A', role='admin'))
        user = User.objects.create_user(None, 'x', full_name='Rafi Ahmed', role='student')
        student = StudentProfile.objects.create(user=user, student_id='243014129')
        dish = MenuItem.objects.create(name='Chicken Biryani', price=Decimal('150'), category='lunch')
        menu = DailyMenu.objects.create(date=WEDNESDAY, meal_type='lunch', is_published=True)
        entry = DailyMenuItem.objects.create(daily_menu=menu, menu_item=dish, available_quantity=10)
        Reservation.objects.create(student=student, daily_menu_item=entry, quantity=2, total_amount=Decimal('300'),
                                   status='paid', reservation_date=WEDNESDAY)

    def test_shows_totals_chart_and_recent_orders(self, _):
        res = self.client.get(self.url)
        self.assertContains(res, 'aria-current="page"><span class="hide-mobile">Accounts</span>')
        self.assertContains(res, '<p class="stat-value">৳300</p>', html=False)
        self.assertContains(res, 'aria-current="page">30 days</a>')
        self.assertContains(res, '<li class="bar-col', count=len(res.context['report'].days))
        self.assertContains(res, 'Wednesday 18 November: ৳300 from 1 order')
        self.assertContains(res, 'Chicken Biryani')
        self.assertContains(res, 'Rafi Ahmed')

    def test_period_choice(self, _):
        self.assertEqual(self.client.get(self.url, {'days': 7}).context['period'], 7)
        self.assertEqual(self.client.get(self.url, {'days': 12}).context['period'], 30)
        self.assertEqual(self.client.get(self.url, {'days': 'x'}).context['period'], 30)

    def test_admins_only(self, _):
        user = User.objects.create_user(None, 'x', full_name='S', role='student')
        StudentProfile.objects.create(user=user, student_id='243014130')
        self.client.force_login(user)
        self.assertRedirects(self.client.get(self.url), reverse('web:home'), target_status_code=302)


@mock.patch('menu.calendar.today', return_value=WEDNESDAY)
class PickupPageTests(TestCase):
    url = reverse('web:admin-pickup')

    def setUp(self):
        from reservations.services import mark_paid

        self.admin = User.objects.create_user('a@ulab.edu.bd', 'x', full_name='Nusrat', role='admin')
        self.client.force_login(self.admin)
        user = User.objects.create_user(None, 'x', full_name='Rafi Ahmed', role='student')
        self.student = StudentProfile.objects.create(user=user, student_id='243014129')
        dish = MenuItem.objects.create(name='Chicken Biryani', price=Decimal('150'), category='lunch')
        menu = DailyMenu.objects.create(date=WEDNESDAY, meal_type='lunch', is_published=True)
        entry = DailyMenuItem.objects.create(daily_menu=menu, menu_item=dish, available_quantity=10)
        self.order = mark_paid(Reservation.objects.create(
            student=self.student, daily_menu_item=entry, quantity=2, total_amount=Decimal('300'),
            reservation_date=WEDNESDAY))

    def test_student_sees_their_code(self, _):
        self.client.force_login(self.student.user)
        code = self.order.pickup_code
        self.assertContains(self.client.get(reverse('web:student-reservations')), f'{code[:3]} {code[3:]}')

    def test_find_then_mark_picked_up(self, _):
        code = self.order.pickup_code
        res = self.client.post(self.url, {'step': 'find', 'code': f'{code[:3]} {code[3:]}'})
        self.assertContains(res, '2 × Chicken Biryani')
        self.assertContains(res, 'Rafi Ahmed')
        self.assertContains(res, 'Mark as picked up')
        res = self.client.post(self.url, {'step': 'confirm', 'order': self.order.id, 'code': code}, follow=True)
        self.assertContains(res, 'Picked up: 2 × Chicken Biryani for Rafi Ahmed.')
        self.assertContains(res, '<strong class="tabular">1</strong> picked up', html=False)
        self.order.refresh_from_db()
        self.assertEqual((self.order.status, self.order.picked_up_by), ('completed', self.admin))
        # The student now sees it as picked up, without the code.
        self.client.force_login(self.student.user)
        page = self.client.get(reverse('web:student-reservations'))
        self.assertContains(page, 'Picked up')
        self.assertNotContains(page, 'pickup-code-digits')

    def test_errors(self, _):
        res = self.client.post(self.url, {'step': 'find', 'code': '12'})
        self.assertContains(res, 'Enter the 6-digit pickup code.', status_code=400)
        wrong = '000000' if self.order.pickup_code != '000000' else '111111'
        res = self.client.post(self.url, {'step': 'confirm', 'order': self.order.id, 'code': wrong})
        self.assertContains(res, f'No paid order has pickup code {wrong}', status_code=400)
        self.assertEqual(Reservation.objects.get(pk=self.order.pk).status, 'paid')

    def test_admins_only(self, _):
        self.client.force_login(self.student.user)
        self.assertRedirects(self.client.get(self.url), reverse('web:home'), target_status_code=302)


class AdminUsersPageTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('boss@digicafe.test', 'pw', full_name='Boss', role='admin')
        self.client.force_login(self.admin)
        self.url = reverse('web:admin-users')

    def test_lists_admins_and_organizations(self):
        User.objects.create_user('o@ngo.org', 'x', full_name='Food Bank', role='organization')
        response = self.client.get(self.url)
        self.assertContains(response, 'Boss')
        self.assertContains(response, 'Food Bank')

    def test_add_admin_with_password(self):
        response = self.client.post(self.url, {
            'kind': 'admin', 'full_name': 'Nusrat  Jahan', 'email': 'Nusrat@Digicafe.test',
            'password': 'long-enough', 'faculty_id': 'CAF-014', 'department': 'Cafeteria',
        })
        self.assertContains(response, 'Added Nusrat Jahan')
        self.assertContains(response, 'The one you entered')
        user = User.objects.get(email='nusrat@digicafe.test')
        self.assertEqual(user.role, 'admin')
        self.assertFalse(user.is_staff)  # web admin pages only, not the Django /admin/ site
        self.assertEqual(user.admin_profile.faculty_id, 'CAF-014')
        self.assertTrue(user.check_password('long-enough'))

    def test_add_organization_with_generated_password(self):
        response = self.client.post(self.url, {
            'kind': 'organization', 'full_name': 'Dhaka Shelter', 'email': 'food@shelter.org', 'password': '',
            'contact_person': 'Rahim', 'phone': '01711000000',
        })
        user = User.objects.get(email='food@shelter.org')
        self.assertEqual(user.role, 'organization')
        self.assertEqual(user.organization_profile.contact_person, 'Rahim')
        password = response.context['created']['password']
        self.assertTrue(password and user.check_password(password))
        self.assertContains(response, password)
        self.assertContains(response, 'shown only once')

    def test_admin_needs_faculty_id_but_organization_does_not(self):
        response = self.client.post(self.url, {'kind': 'admin', 'full_name': 'A', 'email': 'a@x.org', 'password': ''})
        self.assertContains(response, 'Enter the faculty ID', status_code=400)
        response = self.client.post(self.url, {'kind': 'organization', 'full_name': 'B', 'email': 'b@x.org', 'password': ''})
        self.assertEqual(response.status_code, 200)

    def test_duplicates_and_short_passwords_are_refused(self):
        response = self.client.post(self.url, {'kind': 'organization', 'full_name': 'B', 'email': 'BOSS@digicafe.test',
                                               'password': 'short'})
        self.assertContains(response, 'already has an account', status_code=400)
        self.assertContains(response, 'at least 8 characters', status_code=400)
        self.assertEqual(User.objects.count(), 1)

    def test_only_admins_can_add_users(self):
        org = User.objects.create_user('o@ngo.org', 'x', full_name='O', role='organization')
        self.client.force_login(org)
        response = self.client.post(self.url, {'kind': 'admin', 'full_name': 'Sneaky', 'email': 's@x.org',
                                               'password': 'long-enough', 'faculty_id': 'X1'})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(User.objects.filter(email='s@x.org').exists())


class EditDishCaloriesTests(TestCase):
    def setUp(self):
        admin = User.objects.create_user('boss@digicafe.test', 'pw', full_name='Boss', role='admin')
        self.client.force_login(admin)
        self.dish = MenuItem.objects.create(name='Khichuri', price=Decimal('60'), category='lunch', calories=500)

    def url(self, pk=None):
        return reverse('web:edit-dish-calories', args=[pk or self.dish.id])

    def test_list_has_an_edit_button_per_dish(self):
        response = self.client.get(reverse('web:admin-dishes'))
        self.assertContains(response, 'Edit calories for Khichuri')
        self.assertContains(response, self.url())

    def test_change_calories(self):
        response = self.client.post(self.url(), {'calories': '1,200'})
        self.assertRedirects(response, f"{reverse('web:admin-dishes')}?edited={self.dish.id}")
        self.dish.refresh_from_db()
        self.assertEqual(self.dish.calories, 1200)

    def test_empty_clears_the_figure(self):
        self.client.post(self.url(), {'calories': ''})
        self.dish.refresh_from_db()
        self.assertIsNone(self.dish.calories)
        self.assertContains(self.client.get(reverse('web:admin-dishes')), 'No kcal')

    def test_bad_values_reopen_the_dialog(self):
        for value, message in (('abc', 'whole number'), ('9000', 'between 0 and 5,000'), ('-5', 'between 0 and 5,000')):
            response = self.client.post(self.url(), {'calories': value})
            self.assertContains(response, message, status_code=400)
            self.assertContains(response, 'data-auto-open', status_code=400)
        self.dish.refresh_from_db()
        self.assertEqual(self.dish.calories, 500)

    def test_only_admins(self):
        student = User.objects.create_user(None, 'pw', full_name='S', role='student')
        self.client.force_login(student)
        self.client.post(self.url(), {'calories': '1'})
        self.dish.refresh_from_db()
        self.assertEqual(self.dish.calories, 500)
