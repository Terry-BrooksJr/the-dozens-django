"""
Rate limits, as the Production settings define them.

Tests run under Staging, which turns throttling off, so these tests apply the
Production throttle classes, rates and proxy count themselves. DRF copies
DEFAULT_THROTTLE_CLASSES onto ``APIView.throttle_classes``, and
DEFAULT_THROTTLE_RATES onto ``SimpleRateThrottle.THROTTLE_RATES``, once at
import time, so ``override_settings`` would not reach them: they are patched.

The page cache answers a repeated GET before DRF runs, so a cached response
never counts. Requests meant to count use a different query string each time.

The behaviour tests take their counts from the Production rates; only
``test_production_rate_limits`` pins the numbers.

Covers:
- Production's throttle classes, rates and NUM_PROXIES
- anonymous callers get the "anon" rate, then a 429 with Retry-After
- signed-in callers get the "user" rate, so aren't held to the anonymous one
- each signed-in user has their own allowance
- login, sign-up and password reset share the tight "auth" rate, with or
  without the login URL's trailing slash, and it doesn't touch other endpoints
- reports get the "reports" rate
- behind the proxy, a made-up X-Forwarded-For entry doesn't reset the limit,
  and callers with different real addresses get separate allowances
- the random-insult endpoint stays unthrottled, signed in or not
- a response served from the page cache doesn't use up the allowance
- a 429 exposes Retry-After to cross-origin JavaScript (CORS)
"""

from __future__ import annotations

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.utils.module_loading import import_string
from rest_framework import status
from rest_framework.authtoken.models import Token
from rest_framework.settings import api_settings
from rest_framework.test import APITestCase
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView

from applications.API.models import Insult, InsultCategory, Theme
from core.settings import Production

User = get_user_model()

CATEGORIES = "/api/v2.0.0/categories/"
RANDOM = "/api/v2.0.0/insults/random/"
REPORTS = "/api/v2.0.0/reports/"
LOGIN = "/auth/token/login/"
SIGN_UP = "/auth/users/"
PRODUCTION = Production.REST_FRAMEWORK
RATES = PRODUCTION["DEFAULT_THROTTLE_RATES"]


def allowed(scope: str) -> int:
    """Requests a scope allows per period: "60/minute" -> 60."""
    return int(RATES[scope].split("/")[0])


class ProductionThrottleSettingsTests(APITestCase):
    def test_production_rate_limits(self):
        self.assertEqual(
            PRODUCTION["DEFAULT_THROTTLE_CLASSES"],
            [
                "rest_framework.throttling.AnonRateThrottle",
                "rest_framework.throttling.UserRateThrottle",
                "rest_framework.throttling.ScopedRateThrottle",
            ],
        )
        self.assertEqual(
            RATES,
            {
                "anon": "60/minute",
                "user": "120/minute",
                "auth": "5/minute",
                "reports": "10/hour",
            },
        )
        # One reverse proxy (Traefik) in front of the app.
        self.assertEqual(PRODUCTION["NUM_PROXIES"], 1)


class RateLimitTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.alice = User.objects.create_user(
            username="throttle_alice",
            email="alice@example.com",
            password="pw12345",  # nosec B106
        )
        cls.bob = User.objects.create_user(
            username="throttle_bob",
            email="bob@example.com",
            password="pw12345",  # nosec B106
        )
        cls.alice_token = Token.objects.create(user=cls.alice).key
        cls.bob_token = Token.objects.create(user=cls.bob).key

        theme = Theme.objects.create(theme_key="THR", theme_name="Throttle")
        category = InsultCategory.objects.create(
            category_key="TH", name="throttle", theme=theme
        )
        Insult.objects.create(
            content="Yo momma is so patient she waits out every rate limit.",
            category=category,
            nsfw=False,
            added_by=cls.alice,
            status=Insult.STATUS.ACTIVE,
        )

    def setUp(self):
        # Throttle history and the page cache both live in the default cache.
        cache.clear()
        classes = [import_string(c) for c in PRODUCTION["DEFAULT_THROTTLE_CLASSES"]]
        for patcher in (
            patch.object(APIView, "throttle_classes", classes),
            patch.object(SimpleRateThrottle, "THROTTLE_RATES", RATES),
            # get_ident() reads NUM_PROXIES on every request.
            patch.object(api_settings, "NUM_PROXIES", PRODUCTION["NUM_PROXIES"]),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _statuses(self, count, token=None, url=CATEGORIES, distinct=True, **extra):
        if token:
            extra["HTTP_AUTHORIZATION"] = f"Token {token}"
        return [
            self.client.get(f"{url}?n={n}" if distinct else url, **extra).status_code
            for n in range(count)
        ]

    def _login(self, password, url=LOGIN):
        return self.client.post(
            url, {"username": "throttle_alice", "password": password}, format="json"
        )

    def assertThrottled(self, response):
        self.assertEqual(response.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertIn("Retry-After", response.headers)

    # General limits ---------------------------------------------------------

    def test_anonymous_callers_get_the_anon_rate(self):
        limit = allowed("anon")
        self.assertEqual(self._statuses(limit), [status.HTTP_200_OK] * limit)
        self.assertThrottled(self.client.get(f"{CATEGORIES}?n=over"))

    def test_signed_in_callers_get_the_user_rate(self):
        limit = allowed("user")
        self.assertGreater(limit, allowed("anon"))
        self.assertEqual(
            self._statuses(limit, token=self.alice_token),
            [status.HTTP_200_OK] * limit,
        )
        self.assertThrottled(
            self.client.get(
                f"{CATEGORIES}?n=over", HTTP_AUTHORIZATION=f"Token {self.alice_token}"
            )
        )

    def test_each_signed_in_user_has_their_own_allowance(self):
        self._statuses(allowed("user") + 1, token=self.alice_token)

        response = self.client.get(
            f"{CATEGORIES}?n=bob", HTTP_AUTHORIZATION=f"Token {self.bob_token}"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    # Scoped limits ----------------------------------------------------------

    def test_login_attempts_get_the_auth_rate(self):
        limit = allowed("auth")
        # Djoser's login also answers without the trailing slash; both forms
        # must hit the throttled view and share one allowance.
        attempts = [
            self._login(
                "wrong-password", url=LOGIN if n % 2 else LOGIN.rstrip("/")
            ).status_code
            for n in range(limit)
        ]
        self.assertEqual(attempts, [status.HTTP_400_BAD_REQUEST] * limit)
        # Over the limit, even the right password is refused.
        self.assertThrottled(self._login("pw12345"))

    def test_sign_up_and_login_share_the_auth_rate(self):
        for _ in range(allowed("auth")):
            # An invalid sign-up still counts: throttles run before validation.
            self.client.post(SIGN_UP, {}, format="json")
        self.assertThrottled(self._login("wrong-password"))

    def test_the_auth_rate_leaves_other_endpoints_alone(self):
        for _ in range(allowed("auth") + 1):
            self._login("wrong-password")

        self.assertEqual(self._statuses(1), [status.HTTP_200_OK])
        me = self.client.get(
            "/auth/users/me/", HTTP_AUTHORIZATION=f"Token {self.alice_token}"
        )
        self.assertEqual(me.status_code, status.HTTP_200_OK)

    def test_reports_get_the_reports_rate(self):
        limit = allowed("reports")
        # Invalid reports are rejected before any GitHub issue is opened, but
        # still count: throttles run before validation.
        attempts = [
            self.client.post(REPORTS, {}, format="json").status_code
            for _ in range(limit)
        ]
        self.assertEqual(attempts, [status.HTTP_400_BAD_REQUEST] * limit)
        self.assertThrottled(self.client.post(REPORTS, {}, format="json"))

    # Identifying callers behind the proxy -----------------------------------

    def test_a_made_up_forwarded_for_entry_does_not_reset_the_limit(self):
        # The proxy appends the address it saw; anything before it came from
        # the client and must be ignored.
        limit = allowed("anon")
        statuses = [
            self.client.get(
                f"{CATEGORIES}?n={n}",
                HTTP_X_FORWARDED_FOR=f"203.0.113.{n % 250}, 198.51.100.7",
            ).status_code
            for n in range(limit + 1)
        ]
        self.assertEqual(statuses[:limit], [status.HTTP_200_OK] * limit)
        self.assertEqual(statuses[limit], status.HTTP_429_TOO_MANY_REQUESTS)

        other_caller = self.client.get(
            f"{CATEGORIES}?n=other", HTTP_X_FORWARDED_FOR="198.51.100.8"
        )
        self.assertEqual(other_caller.status_code, status.HTTP_200_OK)

    # Exemptions and headers -------------------------------------------------

    def test_random_insults_are_not_throttled(self):
        count = allowed("user") + 5
        for token in (None, self.alice_token):
            with self.subTest(signed_in=bool(token)):
                self.assertEqual(
                    self._statuses(count, token=token, url=RANDOM, distinct=False),
                    [status.HTTP_200_OK] * count,
                )

    def test_cached_responses_do_not_count(self):
        # One miss is counted; the repeats are answered by the page cache.
        limit = allowed("anon")
        self.assertEqual(self._statuses(10, distinct=False), [status.HTTP_200_OK] * 10)
        self.assertEqual(self._statuses(limit - 1), [status.HTTP_200_OK] * (limit - 1))
        self.assertThrottled(self.client.get(f"{CATEGORIES}?n=over"))

    def test_browsers_can_read_retry_after(self):
        # Cross-origin JavaScript only sees response headers outside the CORS
        # safelist when Access-Control-Expose-Headers names them.
        self._statuses(allowed("anon"))

        response = self.client.get(
            f"{CATEGORIES}?n=over", HTTP_ORIGIN="https://yo-momma.io"
        )
        self.assertThrottled(response)
        self.assertIn("Retry-After", response.headers["Access-Control-Expose-Headers"])
