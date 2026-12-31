from io import StringIO

from django.conf import settings as django_settings
from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase, override_settings

from pyobs_weather.authentication.keycloak import resolve_user
from pyobs_weather.authentication.models import KeycloakIdentity


class ResolveUserTests(TestCase):
    def test_creates_a_new_user_on_first_login(self):
        user = resolve_user(
            {
                "sub": "sub-1",
                "email": "new@example.org",
                "preferred_username": "newperson",
            }
        )

        self.assertEqual(user.username, "newperson")
        self.assertEqual(user.email, "new@example.org")
        self.assertEqual(KeycloakIdentity.objects.get(user=user).keycloak_sub, "sub-1")

    def test_new_user_is_created_active(self):
        # Authorization is the PYOBS_AUTH['REQUIRED_GROUPS'] claims gate, not local activation -
        # see pyobs-core's specs/design/shared-authz-keycloak.md.
        user = resolve_user({"sub": "sub-2", "email": "pending@example.org"})
        self.assertTrue(user.is_active)

    def test_new_user_gets_no_staff_or_superuser_flags(self):
        user = resolve_user({"sub": "sub-2b", "email": "plain@example.org"})
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)

    def test_same_sub_resolves_to_the_same_user_on_a_later_login(self):
        first = resolve_user({"sub": "sub-3", "email": "person@example.org"})
        second = resolve_user({"sub": "sub-3", "email": "person@example.org"})

        self.assertEqual(first.pk, second.pk)
        self.assertEqual(User.objects.filter(email="person@example.org").count(), 1)

    def test_links_an_existing_user_by_email_on_first_keycloak_login(self):
        existing = User.objects.create(username="oldstyle", email="legacy@example.org")

        user = resolve_user({"sub": "sub-4", "email": "legacy@example.org"})

        self.assertEqual(user.pk, existing.pk)
        self.assertEqual(KeycloakIdentity.objects.get(user=existing).keycloak_sub, "sub-4")

    def test_links_an_existing_user_by_username_when_email_does_not_match(self):
        existing = User.objects.create(username="noemail")

        user = resolve_user(
            {
                "sub": "sub-5",
                "email": "noemail@example.org",
                "preferred_username": "noemail",
            }
        )

        self.assertEqual(user.pk, existing.pk)
        self.assertEqual(KeycloakIdentity.objects.get(user=existing).keycloak_sub, "sub-5")

    def test_falls_back_to_sub_as_username_without_preferred_username(self):
        user = resolve_user({"sub": "sub-6", "email": "no-username@example.org"})
        self.assertEqual(user.username, "sub-6")


# Enough for Keycloak to count as configured; nothing here talks to it.
_KEYCLOAK = {
    **django_settings.PYOBS_AUTH,
    "SERVER_URL": "https://keycloak.example.org",
    "REALM": "pyobs",
    "CLIENT_ID": "weather",
    "REDIRECT_URI": "https://weather.example.org/accounts/keycloak/callback/",
    "PASSWORD_LOGIN": "",
}
# The pages load static files, which are not collected for tests.
_STORAGES = {
    **django_settings.STORAGES,
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


@override_settings(PYOBS_AUTH=_KEYCLOAK, STORAGES=_STORAGES)
class PasswordLoginTests(TestCase):
    """Local passwords are off once Keycloak is configured, see pyobs_auth.backends."""

    def setUp(self):
        self.admin = User.objects.create_superuser("test-admin", password="secret")
        self.credentials = {"username": "test-admin", "password": "secret"}

    def assertLoggedIn(self, expected, client=None):
        self.assertEqual("_auth_user_id" in (client or self.client).session, expected)

    def test_admin_login_refuses_the_password_and_goes_to_keycloak(self):
        response = self.client.post("/admin/login/", self.credentials)
        self.assertLoggedIn(False)
        self.assertTrue(response["Location"].startswith("/accounts/keycloak/login/"))

    def test_emergency_link_logs_in(self):
        out = StringIO()
        call_command("emergency_link", username="test-admin", stdout=out)
        path = "/accounts/keycloak/emergency/" + out.getvalue().split("/emergency/")[1].strip()
        self.client.post(path)
        self.assertEqual(self.client.get("/admin/").status_code, 200)
        self.assertEqual(self.client.post(path).status_code, 403)

    def test_django_admin_role_opens_the_admin_and_is_revoked(self):
        claims = {"sub": "sub-da", "email": "da@example.org"}
        roles = {"resource_access": {"weather": {"roles": ["django-admin"]}}}
        user = resolve_user({**claims, **roles})
        self.assertTrue(user.is_staff and user.is_superuser)
        user = resolve_user(claims)
        self.assertFalse(user.is_staff or user.is_superuser)

    def test_token_of_another_client_does_not_revoke_the_admin(self):
        claims = {"sub": "sub-da", "email": "da@example.org"}
        roles = {"resource_access": {"weather": {"roles": ["django-admin"]}}}
        resolve_user({**claims, **roles})
        self.assertTrue(resolve_user({**claims, "azp": "web-client"}).is_staff)
