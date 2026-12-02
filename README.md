# DigiCafe API Service

Django REST API for DigiCafe. It uses SQLite for now and JWT for authentication.

## Requirements

- Python 3.12+

## First-time setup

```bash
cd digicafe-api-service

# 1. Create and activate a virtual environment (skip creating it if .venv already exists)
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. Create your local environment file
cp .env.example .env
```

Then open `.env` and set `DJANGO_SECRET_KEY` to a random value. You can generate one with:

```bash
python -c "from django.core.management.utils import get_random_secret_key as g; print(g())"
```

```bash
# 4. Create the database tables
python manage.py migrate
```


```bash
# 5. Create a development admin you can log in with
python manage.py create_dev_admin   # admin@digicafe.test / digicafe-admin
```

Run it again any time to reset that account's password. Pass `--email` and `--password` to
use different details. It refuses to run when `DJANGO_DEBUG` is off.

## Running the server

```bash
source .venv/bin/activate
python manage.py runserver
```

The API runs at **http://localhost:8000**. The Django admin is at http://localhost:8000/admin/.

To use a different port, run e.g. `python manage.py runserver 8080`, and update
`VITE_API_URL` in the frontend's `.env` to match.

## API endpoints

All request and response bodies are JSON with `snake_case` field names.

| Method | Path | Auth | What it does |
|---|---|---|---|
| POST | `/api/auth/signup/` | none | Create an admin account (not used by the frontend). Body: `full_name`, `email`, `faculty_id`, `department` (optional), `password`. Returns `user`, `access`, `refresh`. |
| POST | `/api/auth/login/` | none | Body: `email`, `password`. Returns `user`, `access`, `refresh`. |
| POST | `/api/auth/token/refresh/` | none | Body: `refresh`. Returns a new `access` token. |
| GET | `/api/auth/me/` | Bearer token | The signed-in user. |

Send the access token as `Authorization: Bearer <access>`. Access tokens last 30 minutes,
refresh tokens 7 days.

## Web frontend

The frontend is server-rendered with Django templates in the `web/` app, using session login.

```bash
python manage.py migrate
python manage.py seed_demo_menu     # demo dishes and menus (DEBUG only; replaces menus and reservations)
python manage.py seed_students      # 20 demo students in the enrolled_students roster
python manage.py attach_dish_photos # library photos for dishes that have none (seeding does this too)
python manage.py fill_dish_calories # calorie estimates for dishes that have none (seeding does this too)
python manage.py create_dev_admin
python manage.py create_organization org@digicafe.test "Demo Shelter" --password digicafe-org
python manage.py runserver
```

Then open http://localhost:8000/web/:

- **Students** sign in at `/web/student/login/` with any student ID from the roster, for
  example `221014003` (Tanvir Hasan). The first time, they choose a password; after that they
  sign in with student ID and password. They land on the menu (`/web/student/`).
- **Admins** sign in at `/web/login/` with email `admin@digicafe.test` and password
  `digicafe-admin`, and land on weekly menu planning (`/web/admin/`). Run `create_dev_admin`
  again to reset that password; it refuses to run when `DJANGO_DEBUG` is off.
- **Partner organizations** sign in at `/web/login/` too. The demo one uses email
  `org@digicafe.test` and password `digicafe-org`, and lands on the donated meals
  (`/web/org/`). Run the `create_organization` line above again to reset that password.

Admins add new dishes to the catalog on the **Dishes** page (`/web/admin/dishes/`): a name,
whether it's a Breakfast or Lunch dish, its price, and optionally its calories per plate and a photo. The page also lists the available
dishes, with Breakfast and Lunch tabs. On the weekly menu, the **Add**
button puts a catalog dish on a day's breakfast or lunch with its number of plates and, if
needed, a different price for that day.

### Pickup codes

When an order is paid, it gets a random **6-digit pickup code**. No two paid orders share a
code, and a database constraint enforces this. The student sees the code on My reservations
(shown as `482 913`), and the bKash success message includes it too.

At the counter, an admin opens **Pickup** (`/web/admin/pickup/`) and enters the code. Spaces
and dashes are ignored. The page then shows the order (dish, plates, meal) and the student, so
the admin can check before handing it over. **Mark as picked up** changes the order from paid
to picked up (`completed`) and records when and by whom (`picked_up_at`, `picked_up_by`). The
page also lists today's pickups and how many paid orders are still to be collected today.

- A code works only on the day of its meal. An order for tomorrow, or a missed one from
  yesterday, is shown with the reason but can't be marked picked up.
- A code that has already been used says when the order was picked up.

The rules are in `reservations/services.py`: `mark_paid`, `assign_pickup_code`,
`find_order_by_pickup_code` and `confirm_pickup`. Orders paid before pickup codes existed got
codes in a data migration.

### Donation menu and partner organizations

Admins plan which dishes partner organizations can claim on the **Donations** page
(`/web/admin/donations/`). It works like the weekly menu, with two differences: there is one
list per day (breakfast and lunch dishes together), and only **today and tomorrow** can be
planned. Add dishes with the number of plates and an optional price, then publish the day;
published dishes can't be removed. Each dish shows how many plates have been claimed and how
many are left. Fridays and Saturdays show a reminder that the cafeteria is normally closed.

Partner organizations sign in with their email on the staff sign-in page (`/web/login/`) and
land on their own portal (`/web/org/`):

- **Donated meals** lists the published donation menus for today and tomorrow. They claim a
  number of plates of a dish (up to what's left). Claims are free.
- **My claims** shows each claim's **6-digit pickup code** straight away. They can cancel a
  claim until it's collected, and the plates go back for other organizations.

At the counter the admin enters the code on the **Pickup** page, the same as for students. It
finds students' paid orders and organizations' claims alike (claims are marked "Donation"),
and pickup codes are unique across both. Claims can only be picked up on their day.

Admins add organization accounts on the **Users** page (see below), or from the command line:

```bash
python manage.py create_organization food@shelter.org "Dhaka Shelter" --contact "Rahim Uddin" --phone 01711000000
```

Without `--password` a random password is generated and printed once. Running it again with the
same email updates the details. The rules are in `donations/services.py`.

### Users (adding admins and organizations)

The **Users** page (`/web/admin/users/`) adds new accounts. Choose the type, **Admin** or
**Organization**, and the form shows the fields for it:

- Both: name, email, and a password (at least 8 characters). Leave the password empty to
  generate one; it is shown once on the page after adding, so copy it then.
- Admins: faculty ID (required) and department.
- Organizations: contact person, phone and address (all optional).

Both sign in at `/web/login/`. Admins added here get the web app's admin pages only, not the
Django admin site at `/admin/`. The page also lists all admins and partner organizations.
Students aren't added here; they set up their own accounts from the roster.

### Accounts (sales analytics)

The admin **Accounts** page (`/web/admin/accounts/`) shows sales for the last 7, 30 or 90 days
(30 by default; pick with `?days=`). The figures come from `reservations/reports.py`
(`sales_report`):

- **Sales** are orders that are paid or picked up. Pending, cancelled and refunded orders bring
  in no money.
- Orders count on **the day the meal is served**, not the day they were placed.
- **Revenue** is the price of the plates. **Donations** are shown separately, because they're
  passed on to partner organizations.

The page shows:

- **Tiles:** revenue (with the change from the previous period of the same length), orders and
  plates sold, average order, donations, unpaid orders that can still be paid, and paid orders
  booked for later days.
- **Daily revenue chart:** working days only. Hover a bar for that day's orders, its breakfast
  and lunch split, and donations. There's also a table view.
- **Top dishes:** by revenue.
- **Breakfast and lunch:** sales for each meal, and every order in the period counted by status.
- **Recent orders:** the latest 10, of any status.

### Dish photos

A photo is optional. When adding a dish, admins can pick one from the bundled library or upload
their own (JPEG, PNG or WebP, up to 5 MB). If they do both, the upload is used. Either way, the
file is stored in `media/dishes/` and saved on the dish as `MenuItem.image`. `media/` is
git-ignored, and `runserver` serves it at `/media/` while `DJANGO_DEBUG` is on.

The library is in `menu/static/menu/dishes/`, with one photo for each demo dish. The list of
photos is in `menu/dish_photos.py`. All of the photos come from Wikimedia Commons. Most are
CC BY-SA, so wherever we show one, we must also show its credit (`StockPhoto.credit_line`). The
authors and sources are in `menu/static/menu/dishes/CREDITS.md`. To add a photo to the library,
put the JPEG in that folder and add a `StockPhoto` entry with its credit.

Uploads are shrunk to at most 1200 px and saved as JPEG with their metadata removed. Library
photos record their credit on the dish (`image_credit`, `image_source_url`).

Students see each dish's photo at the top of its card on the menu. A dish with no photo gets a panel with the meal's icon instead.

`seed_demo_menu` gives every demo dish its library photo. To add photos to existing dishes
without re-seeding, run:

```bash
python manage.py attach_dish_photos   # dishes with no photo get the library photo with the same name
```

### Student accounts

There is no sign-up. The university's students are loaded in advance into the
`enrolled_students` roster (student ID and full name); `seed_students` adds 20 demo ones and
is safe to run again. A student ID like `243014129` reads as: `24` enrolled in 2024, `3` third
semester of that year, then programme `014` and serial `129`.

The first time a student signs in, they enter their student ID and choose a password, which
creates their account with the name from the roster. After that they sign in with student ID
and password. Students have no email address.

There is no extra identity check on that first sign-in yet: whoever enters an unclaimed
student ID first sets its password. If a student forgets their password, or someone else
claimed their ID, set a new one from their user's "change password" form in the Django admin
(`/admin/`).

### Student portal

Students browse the published menus from today onwards, pick a day and meal (breakfast or
lunch), and reserve 1 to 5 plates of a dish with an optional donation. Reserving takes the
plates off the dish's remaining stock. A new reservation is **pending** (shown as "Waiting
for payment") until the student pays for it with bKash (see below). Students can cancel a
pending reservation until the day of the meal, which puts the plates back. Cancelling a paid
reservation (with a refund) isn't built yet.

### Calories and the student profile

Each dish can have an estimated calorie figure per plate (`MenuItem.calories`). It's optional:
empty means unknown, which is different from 0. Students see it on the menu cards and in the
reserve dialog. `seed_demo_menu` fills in the estimates from `menu/dish_calories.py`. For
existing dishes, run:

```bash
python manage.py fill_dish_calories   # dishes with no calories get the estimate for the same name
```

Admins can change or clear a dish's calories at any time with the pencil button next to it in
the **Dishes** list. Intake is always worked out from the current figure, so a change also
updates students' totals for meals they've already had.

The student **Profile** page (`/web/student/profile/`) shows the student's details and their
calorie intake. Intake is worked out from reservations each time the page loads, by
`reservations.services.calorie_intake`, and nothing is stored:

- Only **paid** and **picked-up** reservations count. Pending, cancelled and refunded ones don't.
- Each reservation counts all its plates (quantity × kcal per plate).
- Plates of dishes with no calorie figure are left out of the total, and the page says how many.
- Calories are read from the dish, so correcting a dish's figure also corrects past totals.

The page shows today's total (split into breakfast and lunch), a bar chart of the last 7
cafeteria days, the daily average over the days the student ate at the cafeteria in the last 30
days, and paid meals coming up. Students can set an optional daily calorie limit
(`StudentProfile.daily_calorie_limit`, 800 to 6000 kcal). Days over the limit are marked on the
page, and the student gets a notification (see below).

To try the page without reserving and paying for weeks of meals, give a student a made-up meal
history (DEBUG only; the student must have signed in once):

```bash
python manage.py seed_calorie_data 243014129              # breakfast/lunch on most working days, last 30 days
python manage.py seed_calorie_data 243014129 --days 14 --replace
```

Past days become picked-up reservations and today's become paid ones. Days with no menu get one
created. `--replace` first removes that student's earlier fake meals in the range (the ones
with no bKash payment), and `--skip-chance` and `--seed` control the gaps and randomness.

### Notifications

Students have a bell at the top right, next to their name. It shows a count of unread
notifications and opens a tray with the 15 most recent. There are two kinds:

- **Calorie limit crossed:** a day, from today onwards, whose paid meals add up to more than the
  student's daily limit. Opening it goes to the Profile page.
- **Reservation waiting for payment:** one for each pending reservation that can still be paid.
  Opening it goes to My reservations.

Opening a notification marks it read, and "Mark all as read" clears the count. Notifications
are stored in the `notifications` app (`Notification` model).

They are not sent from the places that change reservations. Instead,
`notifications.services.sync_student_notifications` runs each time a student page loads. It
works out which notifications should exist and compares that with the stored ones:

- New ones are added.
- Changed ones are updated (another meal paid that day), keeping their read state.
- Ones that are no longer true are removed: the reservation was paid or cancelled, or the limit
  was raised.

Calorie notifications for past days are kept as history. Because of this, paying, cancelling,
changing the limit and `seed_calorie_data` need no extra code to keep the tray right.

### Payments (bKash)

The `payments/` app takes payments through bKash Tokenized Checkout using
[pybkash](https://github.com/Itsmmdoha/pybkash):

1. On **My reservations**, the student presses **Pay** on a pending reservation. We record a
   `Payment` and send them to bKash's checkout page.
2. bKash sends them back to `/web/student/payments/bkash/callback/?paymentID=…&status=…`.
   On `success` we *execute* the payment, which is the step that takes the money, and
   mark the reservation **paid**. If execute errors, we query bKash for the payment's real
   status before giving up. `cancel` and `failure` leave the reservation pending.

Every attempt is a row in the `payments` table, which you can see in the Django admin. If the
reservation was cancelled while the student was on bKash, the payment is not executed, so no
money is taken. `refund_payment()` in `payments/services.py` refunds a completed payment but
isn't wired into the UI yet.

To try it, put bKash **sandbox** credentials from the bKash developer portal in `.env`
(`BKASH_USERNAME`, `BKASH_PASSWORD`, `BKASH_APP_KEY`, `BKASH_APP_SECRET`, with
`BKASH_SANDBOX=True`). Then pay with a sandbox test wallet. The callback is a browser
redirect, so it works on localhost. The tests use a fake gateway and never call bKash.

The rules live in service modules (`menu/services.py`, `reservations/services.py`), not in
the views.

## Running the tests

```bash
python manage.py test
```

## Environment variables (`.env`)

| Variable | Purpose | Example |
|---|---|---|
| `DJANGO_SECRET_KEY` | Secret used for signing (keep private) | random string |
| `DJANGO_DEBUG` | Show detailed error pages | `True` in development |
| `DJANGO_ALLOWED_HOSTS` | Hostnames the server answers to, comma-separated | `localhost,127.0.0.1` |
| `CORS_ALLOWED_ORIGINS` | Frontend addresses allowed to call the API, comma-separated | `http://localhost:3000,http://127.0.0.1:3000` |
| `BKASH_USERNAME`, `BKASH_PASSWORD`, `BKASH_APP_KEY`, `BKASH_APP_SECRET` | bKash merchant credentials (sandbox ones for development) | from the bKash developer portal |
| `BKASH_SANDBOX` | Use bKash's sandbox instead of live payments | `True` until you go live |
| `BKASH_REDIS_URL` | Optional. Shares the bKash grant token between worker processes | `redis://localhost:6379/0` |

`.env` is git-ignored. Share changes to the variable list via `.env.example`.

## Useful commands

```bash
python manage.py createsuperuser        # create an admin login
python manage.py makemigrations         # after changing models
python manage.py migrate                # apply migrations
python manage.py startapp <name>        # create a new app
pip freeze > requirements.txt           # after installing a new package
```

## Project layout

```
config/            project settings, root URLs, WSGI/ASGI entry points
users/             custom User model (email login + role), admin and student profiles, auth endpoints
menu/              menu models (catalog, daily menus), planning/publishing rules, dish photos and calorie estimates
reservations/      student reservations, the reserve/cancel rules, calorie intake, sales reports, seed_calorie_data
payments/          bKash payments (pybkash wrapper in gateway.py, rules in services.py)
donations/         the donation menu (today and tomorrow) and partner organizations' claims
notifications/     students' notifications (calorie limit crossed, reservations to pay) and the sync rules
web/               server-rendered frontend (templates, static CSS/JS) mounted at /web/
manage.py          Django command-line tool
requirements.txt   pinned Python dependencies
.env.example       template for local environment variables
```
