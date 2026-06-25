#Define what valid input should look like for the registration form and login form using Flask-WTF and WTForms.
import phonenumbers
from flask_wtf import FlaskForm
from flask_wtf.file import FileField
from wtforms import BooleanField, DecimalField, SelectField, StringField, PasswordField, DateField, HiddenField, IntegerField, TextAreaField
from wtforms.validators import DataRequired, Email, Length, EqualTo, ValidationError, Optional, NumberRange
import re


def strong_password(form, field):
    password = field.data
    if not re.search(r'[A-Z]', password):
        raise ValidationError('Password must contain at least one uppercase letter.')
    if not re.search(r'[a-z]', password):
        raise ValidationError('Password must contain at least one lowercase letter.')
    if not re.search(r'[0-9]', password):
        raise ValidationError('Password must contain at least one digit.')
    if not re.search(r'[!@#$%^&*(),.?":{}|<>]', password):
        raise ValidationError('Password must contain at least one special character.')
    
def validate_phone(form, field):
    if not field.data:
        return
    try:
        parsed = phonenumbers.parse(field.data, "SG")
        if not phonenumbers.is_valid_number(parsed):
            raise ValidationError('Please enter a valid phone number.')
    except phonenumbers.NumberParseException:
        raise ValidationError('Please enter a valid phone number.')



    
class RegistrationForm(FlaskForm):
    username = StringField('Username', validators=[DataRequired(), Length(min=3, max=80)])
    email = StringField('Email', validators=[DataRequired(), Email()])
    first_name = StringField('First Name', validators=[Length(max=50)])
    last_name = StringField('Last Name', validators=[Optional(), Length(max=50)])
    phone = StringField('Phone Number', validators=[DataRequired(), validate_phone])
    address = StringField('Address', validators=[Length(max=255)])
    date_of_birth = DateField('Date of Birth', format='%Y-%m-%d', validators=[DataRequired()])
    password = PasswordField('Password', validators=[DataRequired(), Length(min=8), strong_password])
    confirm_password = PasswordField('Confirm Password', validators=[DataRequired(), EqualTo('password', message='Passwords must match.')])

class LoginForm(FlaskForm):
    email    = StringField('Email', validators=[DataRequired(), Email()])
    password = PasswordField('Password', validators=[DataRequired()])

class TotpForm(FlaskForm):
    token = StringField('Authentication Code', validators=[
        DataRequired(),
        Length(min=6, max=6, message='Code must be exactly 6 digits.')
    ])

class ForgotPasswordForm(FlaskForm):
    email = StringField('Email', validators=[DataRequired(), Email()])

class ResendVerificationForm(FlaskForm):
    email = StringField('Email', validators=[DataRequired(), Email()])

class ResetPasswordForm(FlaskForm):
    password         = PasswordField('New Password', validators=[DataRequired(), Length(min=8), strong_password])
    confirm_password = PasswordField('Confirm Password', validators=[DataRequired(), EqualTo('password', message='Passwords must match.')])


class ProfileDetailsForm(FlaskForm):
    first_name = StringField('First Name', validators=[Optional(), Length(max=50)])
    last_name = StringField('Last Name', validators=[Optional(), Length(max=50)])
    phone = StringField('Phone Number', validators=[Optional(), validate_phone])
    address = StringField('Address', validators=[Optional(), Length(max=255)])
    date_of_birth = DateField('Date of Birth', format='%Y-%m-%d', validators=[Optional()])
    current_password = PasswordField('Current Password', validators=[DataRequired()])


class EmailChangeForm(FlaskForm):
    email = StringField('New Email', validators=[DataRequired(), Email()])
    current_password = PasswordField('Current Password', validators=[DataRequired()])


class PasswordChangeForm(FlaskForm):
    current_password = PasswordField('Current Password', validators=[DataRequired()])
    password = PasswordField('New Password', validators=[DataRequired(), Length(min=12)])
    confirm_password = PasswordField(
        'Confirm New Password',
        validators=[DataRequired(), EqualTo('password', message='Passwords must match.')]
    )


class TotpDisableForm(FlaskForm):
    current_password = PasswordField('Current Password', validators=[DataRequired()])
    token = StringField('Authentication Code', validators=[Optional(), Length(min=6, max=6)])


class DeleteAccountForm(FlaskForm):
    current_password = PasswordField('Current Password', validators=[DataRequired()])
    token = StringField('Authentication Code', validators=[Optional(), Length(min=6, max=6)])


class ReviewForm(FlaskForm):
    # ``target_type`` plus exactly one id selects what is being reviewed. The
    # ids below are NEVER trusted for purchase verification - the route
    # re-checks ownership and completion server-side (security note).
    target_type = HiddenField('Target Type', validators=[DataRequired()])
    product_id = HiddenField('Product', validators=[Optional()])
    booking_id = HiddenField('Booking', validators=[Optional()])
    rating = IntegerField(
        'Rating',
        validators=[DataRequired(), NumberRange(min=1, max=5, message='Rating must be between 1 and 5.')],
    )
    body = TextAreaField(
        'Your review',
        validators=[DataRequired(), Length(min=10, max=2000)],
    )
    image = FileField('Review photo', validators=[Optional()])


class AdminTotpForm(FlaskForm):
    token = StringField('Authentication Code', validators=[
        DataRequired(),
        Length(min=6, max=6, message='Code must be exactly 6 digits.'),
    ])


STAFF_ROLE_CHOICES = [
    ('Technician', 'Technician'),
    ('Admin', 'Admin'),
]


class AdminRoleForm(AdminTotpForm):
    # Role changes apply to existing staff only — Customer is intentionally not a
    # selectable target so self-registered customers can never be promoted here.
    role = SelectField(
        'Role',
        choices=STAFF_ROLE_CHOICES,
        validators=[DataRequired()],
    )


class StaffInviteForm(AdminTotpForm):
    username = StringField('Username', validators=[DataRequired(), Length(min=3, max=80)])
    email = StringField('Email', validators=[DataRequired(), Email()])
    role = SelectField('Role', choices=STAFF_ROLE_CHOICES, validators=[DataRequired()])


class ProductAdminForm(FlaskForm):
    name = StringField('Name', validators=[DataRequired(), Length(max=120)])
    slug = StringField('Slug', validators=[Optional(), Length(max=140)])
    category = StringField('Category', validators=[DataRequired(), Length(max=80)])
    description = TextAreaField('Description', validators=[Optional(), Length(max=4000)])
    image_path = StringField('Image path', validators=[Optional(), Length(max=255)])
    price = DecimalField('Price', places=2, validators=[DataRequired(), NumberRange(min=0)])
    stock_quantity = IntegerField('Stock quantity', validators=[DataRequired(), NumberRange(min=0)])
    is_active = BooleanField('Active')


class ServiceOfferingAdminForm(FlaskForm):
    name = StringField('Name', validators=[DataRequired(), Length(max=120)])
    slug = StringField('Slug', validators=[Optional(), Length(max=140)])
    description = TextAreaField('Description', validators=[Optional(), Length(max=4000)])
    base_price = DecimalField('Base price', places=2, validators=[Optional(), NumberRange(min=0)])
    is_active = BooleanField('Active')
