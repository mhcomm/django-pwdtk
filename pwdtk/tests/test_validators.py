import datetime
from unittest import mock

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import get_default_password_validators
from django.utils import timezone

from pwdtk.validators import RegexPasswordValidator, PasswordHistoryValidator, PasswordAgeValidator
from pwdtk.models import PwdData


# -------------------- Password History Validator -----------

class PasswordHistoryValidatorTest(TestCase):
    """Test the PasswordHistoryValidator class."""

    def setUp(self):
        """Set up test data."""
        self.User = get_user_model()
        self.user = self.User.objects.create_user(
            username='testuser',
            email='test@example.com',
            password='oldpassword123'
        )
        # Ensure the user has pwdtk_data
        self.pwd_data = PwdData.get_or_create_for_user(self.user)
        self.validator = PasswordHistoryValidator(history_length=3)

    def test_validate_new_password(self):
        """Test validation with a new password."""
        self.validator.validate('newpassword123', self.user)

    def test_validate_old_password(self):
        """Test validation with the current password."""
        self.validator.password_changed('oldpassword123', self.user)

        with self.assertRaises(ValidationError):
            self.validator.validate('oldpassword123', self.user)

    def test_password_history_length(self):
        """Test that password history is limited to the specified length."""
        self.validator.password_changed('oldpassword123', self.user)

        # Change 1
        self.user.set_password('password2')
        self.user.save()
        self.validator.password_changed('password2', self.user)

        # Change 2
        self.user.set_password('password3')
        self.user.save()
        self.validator.password_changed('password3', self.user)

        # Change 3
        self.user.set_password('password4')
        self.user.save()
        self.validator.password_changed('password4', self.user)

        self.assertEqual(len(self.user.pwdtk_data.password_history), 3)

        # should be able to reuse old psw
        self.validator.validate('oldpassword123', self.user)

        with self.assertRaises(ValidationError):
            self.validator.validate('password2', self.user)

    def test_validate_without_user(self):
        """A password is validated before any user exists, e.g. on registration."""
        self.validator.validate('newpassword123')

    def test_validate_for_a_user_without_pwdtk_data(self):
        """A user who never logged in since pwdtk was installed has no history yet."""
        newcomer = self.User.objects.create_user(username='newcomer', password='oldpassword123')

        self.validator.validate('oldpassword123', newcomer)

    def test_password_changed_creates_pwdtk_data(self):
        """The history of a user without pwdtk data starts with the changed password."""
        newcomer = self.User.objects.create_user(username='newcomer', password='oldpassword123')

        pwd_data = self.validator.password_changed('oldpassword123', newcomer)

        self.assertEqual(pwd_data, PwdData.objects.get(user=newcomer))
        self.assertEqual([old_hash for _, old_hash in pwd_data.password_history], [newcomer.password])

    def test_custom_error_message(self):
        """The error message can be overridden through the validator options."""
        validator = PasswordHistoryValidator(history_length=3, error_messages={'password_reuse': 'nope'})
        validator.password_changed('oldpassword123', self.user)

        with self.assertRaises(ValidationError) as raised:
            validator.validate('oldpassword123', self.user)
        self.assertEqual(raised.exception.messages, ['nope'])

    def test_password_changed_without_user(self):
        """Django declares the user optional, then there is no history to update."""
        self.assertIsNone(self.validator.password_changed('newpassword123'))

    def test_get_help_text(self):
        """The help text tells how many passwords are remembered."""
        self.assertIn('3', self.validator.get_help_text())

# ------------------- Regex Password Validator --------


class RegexPasswordValidatorTest(TestCase):
    """Test the RegexPasswordValidator class."""

    def test_validate_no_pattern(self):
        """Test validation with no pattern set."""
        validator = RegexPasswordValidator(pattern="", pattern_info="")
        validator.validate("password123")
        validator.validate("any_password")
        validator.validate("@#$%^&*")

    def test_validate_with_pattern(self):
        """Test validation with a specific pattern."""
        pattern = r'^(?=.*[A-Za-z])(?=.*\d)[A-Za-z\d]{8,}$'
        pattern_info = "Password must be at least 8 characters and include both letters and numbers."
        validator = RegexPasswordValidator(pattern=pattern, pattern_info=pattern_info)

        # Valid passwords
        validator.validate("password123")
        validator.validate("12345abc")
        validator.validate("abcd1234")

        # Invalid passwords
        with self.assertRaises(ValidationError):
            validator.validate("pass123")
        with self.assertRaises(ValidationError):
            validator.validate("12345678")
        with self.assertRaises(ValidationError):
            validator.validate("password")

    @override_settings(
        PWDTK_PASSWORD_ALLOWED_PATTERN=r'^(?=.*[A-Za-z])(?=.*\d)[A-Za-z\d]{8,}$',
        PWDTK_PASSWORD_DEFAULT_PATTERN_INFO="Must have letters and numbers, at least 8 chars long."
    )
    def test_settings_integration(self):
        """Test the validator uses settings correctly."""
        validator = RegexPasswordValidator()

        self.assertEqual(validator.pattern, r'^(?=.*[A-Za-z])(?=.*\d)[A-Za-z\d]{8,}$')
        self.assertEqual(validator.pattern_info, "Must have letters and numbers, at least 8 chars long.")

        validator.validate("password123")

        with self.assertRaises(ValidationError):
            validator.validate("password")

    def test_custom_error_message(self):
        """The error message can be overridden through the validator options."""
        validator = RegexPasswordValidator(
            pattern=r'^\d+$', pattern_info="digits only",
            error_messages={'password_regex': 'bad: %(pattern_info)s'})

        with self.assertRaises(ValidationError) as raised:
            validator.validate("letters")
        self.assertEqual(raised.exception.messages, ['bad: digits only'])

    def test_get_help_text(self):
        """The help text is the pattern info, or a generic sentence without one."""
        validator = RegexPasswordValidator(pattern=r'^\d+$', pattern_info="digits only")
        self.assertEqual(validator.get_help_text(), "digits only")

        validator = RegexPasswordValidator(pattern=r'^\d+$', pattern_info="")
        self.assertIn("pattern", validator.get_help_text())

# ------------------- Password Age Validator --------


class PasswordAgeValidatorTest(TestCase):
    """Test the PasswordAgeValidator class."""

    def setUp(self):
        """Set up test data."""
        self.User = get_user_model()
        self.user = self.User.objects.create_user(
            username='testuser',
            email='test@example.com',
            password='oldpassword123'
        )
        self.pwd_data = PwdData.get_or_create_for_user(self.user)
        self.validator = PasswordAgeValidator(max_age=30)

    def test_validate_rejects_the_current_password(self):
        """A renewal must not reuse the current password."""
        self.validator.validate('newpassword123', self.user)

        with self.assertRaises(ValidationError):
            self.validator.validate('oldpassword123', self.user)

    def test_password_changed_resets_must_renew(self):
        """A password change lifts a forced renewal and dates the password."""
        self.pwd_data.must_renew = True
        self.pwd_data.last_change_time = timezone.now() - datetime.timedelta(days=365)
        self.pwd_data.save()
        self.user.set_password('newpassword123')
        self.user.save()

        pwd_data = self.validator.password_changed('newpassword123', self.user)

        self.assertFalse(pwd_data.must_renew)
        pwd_data.refresh_from_db()
        self.assertFalse(pwd_data.must_renew)
        self.assertLess(timezone.now() - pwd_data.last_change_time, datetime.timedelta(minutes=1))

    def test_custom_error_message(self):
        """The error message can be overridden through the validator options."""
        validator = PasswordAgeValidator(max_age=30, error_messages={'password_not_changed': 'nope'})

        with self.assertRaises(ValidationError) as raised:
            validator.validate('oldpassword123', self.user)
        self.assertEqual(raised.exception.messages, ['nope'])

    def test_password_changed_without_user(self):
        """Django declares the user optional, then there is no age to update."""
        self.assertIsNone(self.validator.password_changed('newpassword123'))

    def test_get_help_text(self):
        """The help text tells that the password must actually change."""
        self.assertIn("current password", self.validator.get_help_text())


# ------------------- Runtime settings changes --------

PWDTK_VALIDATORS = [
    {'NAME': 'pwdtk.validators.PasswordHistoryValidator'},
    {'NAME': 'pwdtk.validators.RegexPasswordValidator'},
    {'NAME': 'pwdtk.validators.PasswordAgeValidator'},
]

DIGITS_PATTERN = r'^\d+$'
DIGITS_INFO = 'Digits only.'
LETTERS_PATTERN = r'^[a-z]+$'
LETTERS_INFO = 'Lowercase letters only.'


class MutableSettingsType(type):
    """Stand-in for a PWDTK_CUSTOM_SETTINGS_CLS whose values change at runtime."""

    def __getattr__(cls, key):
        try:
            return cls.values[key]
        except KeyError:
            raise AttributeError(key)


class MutableSettings(metaclass=MutableSettingsType):
    """Settings class answering every attribute from the mutable `values` dict."""
    values = {}


@override_settings(AUTH_PASSWORD_VALIDATORS=PWDTK_VALIDATORS)
class RuntimeSettingsChangeTest(TestCase):
    """The default validators follow PWDTK settings changed after they were built.

    Django caches the validator instances per process and only drops them
    when AUTH_PASSWORD_VALIDATORS itself changes, so the instances built in
    setUp survive every PWDTK_* override below.
    """

    def setUp(self):
        """Create a user with pwdtk data and pick up the cached validators."""
        self.User = get_user_model()
        self.user = self.User.objects.create_user(
            username='testuser',
            email='test@example.com',
            password='password0',
        )
        self.pwd_data = PwdData.get_or_create_for_user(self.user)
        validators = get_default_password_validators()
        self.history_validator = self._get_validator(validators, PasswordHistoryValidator)
        self.regex_validator = self._get_validator(validators, RegexPasswordValidator)
        self.age_validator = self._get_validator(validators, PasswordAgeValidator)

    @staticmethod
    def _get_validator(validators, validator_cls):
        """Return the single instance of validator_cls among validators."""
        matches = [val for val in validators if isinstance(val, validator_cls)]
        assert len(matches) == 1
        return matches[0]

    def assert_default_validators_unchanged(self):
        """The cached validator instances are still the ones built in setUp."""
        validators = get_default_password_validators()
        self.assertIs(self._get_validator(validators, PasswordHistoryValidator), self.history_validator)
        self.assertIs(self._get_validator(validators, RegexPasswordValidator), self.regex_validator)
        self.assertIs(self._get_validator(validators, PasswordAgeValidator), self.age_validator)

    def change_password(self, password):
        """Set a new password and record it in the history."""
        self.user.set_password(password)
        self.user.save()
        self.history_validator.password_changed(password, self.user)

    def test_regex_pattern_follows_settings(self):
        """Switching the pattern switches what is rejected and the error text."""
        with override_settings(PWDTK_PASSWORD_ALLOWED_PATTERN=DIGITS_PATTERN,
                               PWDTK_PASSWORD_DEFAULT_PATTERN_INFO=DIGITS_INFO):
            self.assert_default_validators_unchanged()
            self.regex_validator.validate('123')
            with self.assertRaises(ValidationError) as ctx:
                self.regex_validator.validate('abc')
            self.assertIn(DIGITS_INFO, ctx.exception.messages[0])
            self.assertEqual(self.regex_validator.get_help_text(), DIGITS_INFO)

        with override_settings(PWDTK_PASSWORD_ALLOWED_PATTERN=LETTERS_PATTERN,
                               PWDTK_PASSWORD_DEFAULT_PATTERN_INFO=LETTERS_INFO):
            self.assert_default_validators_unchanged()
            self.regex_validator.validate('abc')
            with self.assertRaises(ValidationError) as ctx:
                self.regex_validator.validate('123')
            self.assertIn(LETTERS_INFO, ctx.exception.messages[0])
            self.assertNotIn(DIGITS_INFO, ctx.exception.messages[0])
            self.assertEqual(self.regex_validator.get_help_text(), LETTERS_INFO)

    def test_regex_empty_pattern_disables_check(self):
        """An empty pattern set at runtime disables the check."""
        with override_settings(PWDTK_PASSWORD_ALLOWED_PATTERN=DIGITS_PATTERN):
            with self.assertRaises(ValidationError):
                self.regex_validator.validate('abc')

        with override_settings(PWDTK_PASSWORD_ALLOWED_PATTERN=''):
            self.assert_default_validators_unchanged()
            self.regex_validator.validate('abc')
            self.regex_validator.validate('')

    def test_history_length_follows_settings(self):
        """The history truncation, error and help texts follow the length setting."""
        with override_settings(PWDTK_PASSWD_HISTORY_LEN=2):
            self.assert_default_validators_unchanged()
            for password in ('password1', 'password2', 'password3'):
                self.change_password(password)
            self.assertEqual(len(self.pwd_data.password_history), 2)
            self.assertIn('last 2 passwords', self.history_validator.get_help_text())
            with self.assertRaises(ValidationError) as ctx:
                self.history_validator.validate('password3', self.user)
            self.assertIn('last 2 passwords', ctx.exception.messages[0])

        with override_settings(PWDTK_PASSWD_HISTORY_LEN=4):
            self.assert_default_validators_unchanged()
            for password in ('password4', 'password5', 'password6'):
                self.change_password(password)
            self.assertEqual(len(self.pwd_data.password_history), 4)
            self.assertIn('last 4 passwords', self.history_validator.get_help_text())
            with self.assertRaises(ValidationError) as ctx:
                self.history_validator.validate('password6', self.user)
            self.assertIn('last 4 passwords', ctx.exception.messages[0])

        with override_settings(PWDTK_PASSWD_HISTORY_LEN=1):
            self.assert_default_validators_unchanged()
            self.change_password('password7')
            self.assertEqual(len(self.pwd_data.password_history), 1)
            self.assertIn('last 1 passwords', self.history_validator.get_help_text())

    def test_max_age_follows_settings(self):
        """compute_must_renew() follows the age setting, 0 still meaning never."""
        ten_days = 10 * 24 * 60 * 60
        self.pwd_data.last_change_time = timezone.now() - datetime.timedelta(seconds=ten_days)

        with override_settings(PWDTK_PASSWD_AGE=3 * ten_days):
            self.assert_default_validators_unchanged()
            self.assertEqual(self.age_validator.max_age, 3 * ten_days)
            self.assertFalse(self.pwd_data.compute_must_renew())

        with override_settings(PWDTK_PASSWD_AGE=ten_days // 2):
            self.assert_default_validators_unchanged()
            self.assertEqual(self.age_validator.max_age, ten_days // 2)
            self.assertTrue(self.pwd_data.compute_must_renew())

        with override_settings(PWDTK_PASSWD_AGE=0):
            self.assert_default_validators_unchanged()
            self.assertEqual(self.age_validator.max_age, 0)
            self.assertFalse(self.pwd_data.compute_must_renew())

    def test_explicit_options_ignore_settings(self):
        """A validator built with explicit options keeps them whatever the settings."""
        history_validator = PasswordHistoryValidator(history_length=7)
        regex_validator = RegexPasswordValidator(pattern=DIGITS_PATTERN, pattern_info=DIGITS_INFO)
        age_validator = PasswordAgeValidator(max_age=1234)

        with override_settings(PWDTK_PASSWD_HISTORY_LEN=2,
                               PWDTK_PASSWORD_ALLOWED_PATTERN=LETTERS_PATTERN,
                               PWDTK_PASSWORD_DEFAULT_PATTERN_INFO=LETTERS_INFO,
                               PWDTK_PASSWD_AGE=5678):
            self.assertEqual(history_validator.history_length, 7)
            self.assertIn('last 7 passwords', history_validator.get_help_text())
            self.assertEqual(regex_validator.pattern, DIGITS_PATTERN)
            self.assertEqual(regex_validator.pattern_info, DIGITS_INFO)
            regex_validator.validate('123')
            with self.assertRaises(ValidationError) as ctx:
                regex_validator.validate('abc')
            self.assertIn(DIGITS_INFO, ctx.exception.messages[0])
            self.assertEqual(age_validator.max_age, 1234)

            # The settings-backed instances see the override, the explicit ones do not.
            self.assertEqual(self.history_validator.history_length, 2)
            self.assertEqual(self.regex_validator.pattern, LETTERS_PATTERN)
            self.assertEqual(self.age_validator.max_age, 5678)

    def test_attribute_assignment_overrides_settings(self):
        """Assigning an attribute overrides the setting, as before 2.0.6."""
        # Fresh instances: the cached default validators are shared by every test.
        history_validator = PasswordHistoryValidator()
        regex_validator = RegexPasswordValidator()
        age_validator = PasswordAgeValidator()

        with override_settings(PWDTK_PASSWD_HISTORY_LEN=2,
                               PWDTK_PASSWORD_ALLOWED_PATTERN=LETTERS_PATTERN,
                               PWDTK_PASSWORD_DEFAULT_PATTERN_INFO=LETTERS_INFO,
                               PWDTK_PASSWD_AGE=5678):
            self.assertEqual(history_validator.history_length, 2)
            self.assertEqual(regex_validator.pattern, LETTERS_PATTERN)
            self.assertEqual(regex_validator.pattern_info, LETTERS_INFO)
            self.assertEqual(age_validator.max_age, 5678)

            history_validator.history_length = 9
            regex_validator.pattern = DIGITS_PATTERN
            regex_validator.pattern_info = DIGITS_INFO
            age_validator.max_age = 42
            self.assertEqual(history_validator.history_length, 9)
            self.assertEqual(regex_validator.pattern, DIGITS_PATTERN)
            self.assertEqual(regex_validator.pattern_info, DIGITS_INFO)
            self.assertEqual(age_validator.max_age, 42)

    def test_custom_settings_class_values_change_between_calls(self):
        """A custom settings class is read again at each use."""
        MutableSettings.values = {
            'PWDTK_PASSWORD_ALLOWED_PATTERN': DIGITS_PATTERN,
            'PWDTK_PASSWORD_DEFAULT_PATTERN_INFO': DIGITS_INFO,
            'PWDTK_PASSWD_HISTORY_LEN': 2,
            'PWDTK_PASSWD_AGE': 100,
        }
        with mock.patch('pwdtk.validators.PwdtkSettings', MutableSettings):
            regex_validator = RegexPasswordValidator()
            history_validator = PasswordHistoryValidator()
            age_validator = PasswordAgeValidator()

            regex_validator.validate('123')
            with self.assertRaises(ValidationError) as ctx:
                regex_validator.validate('abc')
            self.assertIn(DIGITS_INFO, ctx.exception.messages[0])
            self.assertEqual(history_validator.history_length, 2)
            self.assertEqual(age_validator.max_age, 100)

            MutableSettings.values = {
                'PWDTK_PASSWORD_ALLOWED_PATTERN': LETTERS_PATTERN,
                'PWDTK_PASSWORD_DEFAULT_PATTERN_INFO': LETTERS_INFO,
                'PWDTK_PASSWD_HISTORY_LEN': 5,
                'PWDTK_PASSWD_AGE': 200,
            }
            regex_validator.validate('abc')
            with self.assertRaises(ValidationError) as ctx:
                regex_validator.validate('123')
            self.assertIn(LETTERS_INFO, ctx.exception.messages[0])
            self.assertEqual(history_validator.history_length, 5)
            self.assertEqual(age_validator.max_age, 200)
