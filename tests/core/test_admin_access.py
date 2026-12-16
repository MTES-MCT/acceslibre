import pytest
from django.core.management import call_command
from django.test import Client, override_settings
from django.urls import NoReverseMatch, reverse
from django_otp.oath import totp
from django_otp.plugins.otp_totp.models import TOTPDevice
from waffle.models import Switch
from waffle.testutils import override_switch

from erp.models import ExternalSource
from tests.factories import ErpFactory, ExternalSourceFactory, UserFactory
from tests.utils import otp_force_login

PASSWORD = "Abc12345!"


@pytest.fixture
def staff_user():
    user = UserFactory(is_staff=True)
    user.set_password(PASSWORD)
    user.save()
    return user


@pytest.fixture
def panoramax_erp():
    erp = ErpFactory(with_accessibility=True)
    ExternalSourceFactory(erp=erp, source=ExternalSource.SOURCE_PANORAMAX, source_id="image-id|1.0,2.0")
    return erp


def has_panoramax_image(erp):
    return erp.sources.filter(source=ExternalSource.SOURCE_PANORAMAX).exists()


def remove_url(erp):
    return reverse("panoramax_remove", kwargs={"erp_slug": erp.slug})


@pytest.mark.django_db
class TestAdminLoginRedirect:
    def test_staff_without_device_is_sent_to_2fa_setup(self, client, staff_user):
        # Staff user without 2FA: sent to the 2FA setup.
        client.force_login(staff_user)

        response = client.get(reverse("admin:login"), {"next": "/admin/"})

        assert response.status_code == 302
        assert response.url == reverse("two_factor:setup")

    def test_staff_with_device_but_unverified_session_is_sent_to_2fa_login(self, client, staff_user):
        # Staff user with 2FA, but logged in without a token: sent to the 2FA login.
        TOTPDevice.objects.create(user=staff_user, name="default")
        client.force_login(staff_user)

        response = client.get(reverse("admin:login"), {"next": "/admin/"})

        assert response.status_code == 302
        assert response.url == f"{reverse('two_factor:login')}?next=/admin/"

    def test_verified_staff_is_sent_to_admin_index(self, client, staff_user):
        # Staff user with a verified 2FA session: sent to the admin index.
        otp_force_login(client, staff_user)

        response = client.get(reverse("admin:login"), {"next": "/admin/"})

        assert response.status_code == 302
        assert response.url == reverse("admin:index")

    def test_staff_logged_in_without_token_can_reach_the_admin_with_one(self, client, staff_user):
        # Full journey: credentials, then TOTP token, then access to the admin.
        device = TOTPDevice.objects.create(user=staff_user, name="default")
        client.force_login(staff_user)
        login_url = client.get(reverse("admin:index"), follow=True).redirect_chain[-1][0]
        step_field = "custom_two_factor_login_view-current_step"

        response = client.post(
            login_url, {step_field: "auth", "auth-username": staff_user.username, "auth-password": PASSWORD}
        )
        assert response.status_code == 200
        assert response.context["wizard"]["steps"].current == "token"

        # totp() returns an int: keep the leading zeros, the form expects exactly 6 digits
        token = f"{totp(device.bin_key):06d}"
        response = client.post(login_url, {step_field: "token", "token-otp_token": token})
        assert response.status_code == 302
        assert response.url == reverse("admin:index")
        assert client.get(response.url).status_code == 200


@pytest.mark.django_db
class TestPanoramaxRemoval:
    def test_anonymous_cannot_remove(self, client, panoramax_erp):
        # Anonymous visitor: redirected to the login, the photo is kept.
        response = client.post(remove_url(panoramax_erp))

        assert response.status_code == 302
        assert response.url.startswith(reverse("admin:login"))
        assert has_panoramax_image(panoramax_erp)

    def test_regular_user_cannot_remove(self, client, panoramax_erp):
        # Logged in user who is not staff: redirected, the photo is kept.
        client.force_login(UserFactory())

        response = client.post(remove_url(panoramax_erp))

        assert response.status_code == 302
        assert has_panoramax_image(panoramax_erp)

    def test_staff_without_verified_2fa_cannot_remove(self, client, staff_user, panoramax_erp):
        # Staff user without a verified 2FA session: redirected to the login, the photo is kept.
        client.force_login(staff_user)

        response = client.post(remove_url(panoramax_erp))

        assert response.status_code == 302
        assert response.url.startswith(reverse("admin:login"))
        assert has_panoramax_image(panoramax_erp)

    def test_staff_with_verified_2fa_can_remove(self, client, staff_user, panoramax_erp):
        # Staff user with a verified 2FA session: the photo is removed.
        otp_force_login(client, staff_user)

        response = client.post(remove_url(panoramax_erp))

        assert response.status_code == 302
        assert not has_panoramax_image(panoramax_erp)

    def test_following_a_link_does_not_remove(self, client, staff_user, panoramax_erp):
        # A simple link (GET) removes nothing and leads back to the ERP page.
        otp_force_login(client, staff_user)

        response = client.get(remove_url(panoramax_erp), follow=True)

        assert response.status_code == 200
        assert "erp/index.html" in [t.name for t in response.templates]
        assert has_panoramax_image(panoramax_erp)

    def test_cannot_remove_without_csrf_token(self, staff_user, panoramax_erp):
        # POST without a CSRF token: rejected (403), the photo is kept.
        client = Client(enforce_csrf_checks=True)
        otp_force_login(client, staff_user)

        response = client.post(remove_url(panoramax_erp))

        assert response.status_code == 403
        assert has_panoramax_image(panoramax_erp)

    def test_can_remove_from_the_erp_page_form(self, staff_user, panoramax_erp):
        # The form of the ERP page works with its real CSRF token.
        client = Client(enforce_csrf_checks=True)
        otp_force_login(client, staff_user)
        page = client.get(panoramax_erp.get_absolute_url())
        assert f'<form method="post" action="{remove_url(panoramax_erp)}">' in page.content.decode()

        response = client.post(
            remove_url(panoramax_erp), {"csrfmiddlewaretoken": page.context["csrf_token"]}, follow=True
        )

        assert response.status_code == 200
        assert not has_panoramax_image(panoramax_erp)

    @override_settings(REQUIRE_2FA=False)
    def test_staff_can_remove_without_2fa_when_it_is_not_required(self, client, staff_user, panoramax_erp):
        # REQUIRE_2FA = False (local dev): staff can remove the photo without 2FA.
        client.force_login(staff_user)

        response = client.post(remove_url(panoramax_erp))

        assert response.status_code == 302
        assert not has_panoramax_image(panoramax_erp)


@pytest.mark.django_db
class TestMaintenanceMode:
    @pytest.fixture(autouse=True)
    def flush_switch_cache(self):
        # The cache outlives the test transaction: do not leave the other tests in maintenance.
        yield
        Switch(name="MAINTENANCE_MODE").flush()

    def test_site_is_up_by_default(self, client):
        # No switch: the site is up.
        assert client.get(reverse("home")).status_code == 200

    @override_switch("MAINTENANCE_MODE", True)
    def test_site_is_down_when_switch_is_active(self, client):
        # Active switch: the 503 page is served.
        response = client.get(reverse("home"))

        assert response.status_code == 503
        assert "503.html" in [t.name for t in response.templates]

    @override_switch("MAINTENANCE_MODE", True)
    def test_2fa_login_stays_reachable_during_maintenance(self, client):
        # The 2FA login is still reachable during the maintenance.
        response = client.get(reverse("admin:index"), follow=True)

        assert response.status_code == 200
        assert "two_factor/core/login.html" in [t.name for t in response.templates]

    def test_switch_can_be_turned_off_from_the_admin_during_maintenance(
        self, client, django_capture_on_commit_callbacks
    ):
        # A superuser can turn the maintenance off from the admin, and the site is back.
        with django_capture_on_commit_callbacks(execute=True):
            switch = Switch.objects.create(name="MAINTENANCE_MODE", active=True)
        otp_force_login(client, UserFactory(is_staff=True, is_superuser=True))
        assert client.get(reverse("home")).status_code == 503

        with django_capture_on_commit_callbacks(execute=True):
            response = client.post(
                reverse("admin:waffle_switch_changelist"),
                {"action": "disable_switches", "_selected_action": [switch.pk]},
            )

        assert response.status_code == 302
        assert client.get(reverse("home")).status_code == 200

    def test_command_drives_the_switch(self, client, django_capture_on_commit_callbacks):
        # The `maintenance_mode on` / `off` command drives the switch.
        with django_capture_on_commit_callbacks(execute=True):
            call_command("maintenance_mode", "on")
        assert Switch.objects.get(name="MAINTENANCE_MODE").active is True
        assert client.get(reverse("home")).status_code == 503

        with django_capture_on_commit_callbacks(execute=True):
            call_command("maintenance_mode", "off")
        assert client.get(reverse("home")).status_code == 200

    @pytest.mark.parametrize("name", ["maintenance_mode_on", "maintenance_mode_off"])
    def test_mode_cannot_be_switched_by_url(self, name):
        # The former on / off routes no longer exist.
        with pytest.raises(NoReverseMatch):
            reverse(name)

    def test_superuser_cannot_switch_mode_by_url(self, client):
        # The former URL returns a 404, even for a superuser, and the site stays up.
        otp_force_login(client, UserFactory(is_staff=True, is_superuser=True))

        assert client.get("/maintenance-mode/on/").status_code == 404
        assert client.get(reverse("home")).status_code == 200
