from decimal import Decimal

from django import forms
from django.contrib.auth import authenticate
from django.core.exceptions import ValidationError as DjangoValidationError

from menu.models import MealType, MenuCategory, MenuItem
from menu.services import available_menu_items
from reservations.services import MAX_PLATES_PER_RESERVATION
from users.models import STUDENT_ID_FORMAT, EnrolledStudent, User

INCORRECT_LOGIN = 'Incorrect email or password.'


class LoginForm(forms.Form):
    email = forms.EmailField(error_messages={'required': 'Enter a valid email address', 'invalid': 'Enter a valid email address'})
    password = forms.CharField(strip=False, error_messages={'required': 'Enter your password'})

    def __init__(self, request=None, *args, **kwargs):
        self.request = request
        self.user = None
        super().__init__(*args, **kwargs)

    def clean_email(self):
        return self.cleaned_data['email'].strip().lower()

    def clean(self):
        email = self.cleaned_data.get('email')
        password = self.cleaned_data.get('password')
        if email and password:
            # ModelBackend rejects inactive users too, so they get the same message.
            self.user = authenticate(self.request, username=email, password=password)
            if self.user is None:
                raise forms.ValidationError(INCORRECT_LOGIN)
        return self.cleaned_data


class AddMenuItemForm(forms.Form):
    """The 'Add to breakfast/lunch' dialog. Each meal cell renders its own copy with a unique prefix."""

    MODE_CHOICES = [('existing', 'From catalog'), ('new', 'New item')]
    price_error = {'invalid': 'Enter a valid price', 'min_value': 'Enter a valid price'}

    date = forms.DateField(widget=forms.HiddenInput)
    meal_type = forms.ChoiceField(choices=MealType.choices, widget=forms.HiddenInput)
    mode = forms.ChoiceField(choices=MODE_CHOICES, initial='existing')
    menu_item = forms.ModelChoiceField(queryset=MenuItem.objects.none(), required=False,
                                       error_messages={'invalid_choice': 'Choose an item'})
    name = forms.CharField(max_length=150, required=False)
    description = forms.CharField(required=False, widget=forms.Textarea)
    price = forms.DecimalField(max_digits=10, decimal_places=2, min_value=0.01, required=False,
                               error_messages=price_error)
    category = forms.ChoiceField(choices=MenuCategory.choices, required=False)
    quantity = forms.IntegerField(min_value=1, error_messages={
        'required': 'Enter a whole number', 'invalid': 'Enter a whole number', 'min_value': 'Must be at least 1',
    })
    price_override = forms.DecimalField(max_digits=10, decimal_places=2, min_value=0.01, required=False,
                                        error_messages=price_error)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['menu_item'].queryset = available_menu_items()

    def clean(self):
        data = super().clean()
        if data.get('mode') == 'existing':
            if not data.get('menu_item') and 'menu_item' not in self.errors:
                self.add_error('menu_item', 'Choose an item')
        else:
            if not (data.get('name') or '').strip():
                self.add_error('name', 'Enter a name')
            if data.get('price') is None and 'price' not in self.errors:
                self.add_error('price', 'Enter a valid price')
            if not data.get('category'):
                data['category'] = data.get('meal_type')
        return data


class StudentIdForm(forms.Form):
    """Step 1 of student sign-in: which student is this?"""

    student_id = forms.CharField(max_length=20, error_messages={'required': 'Enter your student ID'})

    def clean_student_id(self):
        value = ''.join(self.cleaned_data['student_id'].split()).replace('-', '')
        try:
            STUDENT_ID_FORMAT(value)
        except DjangoValidationError:
            raise forms.ValidationError('Enter your 9-digit student ID, for example 243014129.')
        self.roster_entry = EnrolledStudent.objects.filter(student_id=value).first()
        if self.roster_entry is None:
            raise forms.ValidationError(
                f"We couldn't find student ID {value}. Check the number, or ask the cafeteria office."
            )
        return value


class StudentPasswordForm(forms.Form):
    """Step 2 for a student who has already set a password."""

    password = forms.CharField(strip=False, error_messages={'required': 'Enter your password'})


class SetPasswordForm(forms.Form):
    """Step 2 the first time a student signs in: choose a password."""

    password = forms.CharField(strip=False, error_messages={'required': 'Choose a password'})
    password_confirm = forms.CharField(strip=False, error_messages={'required': 'Type the password again'})

    def __init__(self, *args, roster_entry, **kwargs):
        self.roster_entry = roster_entry
        super().__init__(*args, **kwargs)

    def clean(self):
        # Kept simple on purpose: no length or strength rules, the two entries just have to match.
        data = super().clean()
        password, confirm = data.get('password'), data.get('password_confirm')
        if password and confirm and password != confirm:
            self.add_error('password_confirm', "The passwords don't match")
        return data


class ReserveForm(forms.Form):
    """makeReservation(dailyMenuItemId, qty, donationAmt)."""

    daily_menu_item = forms.IntegerField(widget=forms.HiddenInput)
    quantity = forms.IntegerField(min_value=1, max_value=MAX_PLATES_PER_RESERVATION, initial=1, error_messages={
        'required': 'Choose how many plates', 'invalid': 'Enter a whole number',
        'min_value': 'Reserve at least 1 plate',
        'max_value': f'You can reserve up to {MAX_PLATES_PER_RESERVATION} plates at a time',
    })
    donation_amount = forms.DecimalField(max_digits=10, decimal_places=2, min_value=0, required=False,
                                         error_messages={'invalid': 'Enter an amount in taka', 'min_value': 'Enter an amount in taka'})

    def clean_donation_amount(self):
        return self.cleaned_data.get('donation_amount') or Decimal('0')
