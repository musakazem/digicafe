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
| POST | `/api/auth/signup/` | none | Create an admin account (not used by the frontend). Body: `full_name`, `email`, `employee_id`, `department` (optional), `password`. Returns `user`, `access`, `refresh`. |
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
python manage.py create_dev_admin
python manage.py runserver
```

Then open http://localhost:8000/web/:

- **Students** sign in at `/web/student/login/` with any student ID from the roster, for
  example `221014003` (Tanvir Hasan). The first time, they choose a password; after that they
  sign in with student ID and password. They land on the menu (`/web/student/`).
- **Admins** sign in at `/web/login/` with email `admin@digicafe.test` and password
  `digicafe-admin`, and land on weekly menu planning (`/web/admin/`). Run `create_dev_admin`
  again to reset that password; it refuses to run when `DJANGO_DEBUG` is off.

Admins add new dishes to the catalog on the **Dishes** page (`/web/admin/dishes/`): a name,
whether it's a Breakfast or Lunch dish, and its price. The page also lists the available
dishes, with Breakfast and Lunch tabs. On the weekly menu, the **Add**
button puts a catalog dish on a day's breakfast or lunch with its number of plates and, if
needed, a different price for that day.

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
plates off the dish's remaining stock. Payment isn't built yet, so reservations stay
**pending** (shown as "Waiting for payment"), and students can cancel a pending reservation
until the day of the meal, which puts the plates back.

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
menu/              menu models (catalog, daily menus) and the planning/publishing rules
reservations/      student reservations and the reserve/cancel rules
web/               server-rendered frontend (templates, static CSS/JS) mounted at /web/
manage.py          Django command-line tool
requirements.txt   pinned Python dependencies
.env.example       template for local environment variables
```
