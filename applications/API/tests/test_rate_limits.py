"""
Rate limits, as the Production settings define them.

Tests run under Staging, which turns throttling off, so these tests apply the
Production throttle classes and rates themselves. DRF copies
DEFAULT_THROTTLE_CLASSES onto ``APIView.throttle_classes``, and
DEFAULT_THROTTLE_RATES onto ``SimpleRateThrottle.THROTTLE_RATES``, once at
import time, so ``override_settings`` would not reach them: they are patched.

The page cache answers a repeated GET before DRF runs, so a cached response
never counts. Requests meant to count use a different query string each time.

Covers:
- Production enables AnonRateThrottle and UserRateThrottle, at 4 and 12 a minute
- an anonymous caller gets a 429 (with Retry-After) on the 5th request
- a signed-in caller gets 12 requests, so isn't held to the anonymous limit
- each signed-in user has their own allowance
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
from rest_framework.test import APITestCase
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView

from applications.API.models import Insult, InsultCategory, Theme
from core.settings import Production

User = get_user_model()

CATEGORIES = "/api/v2.0.0/categories/"
RANDOM = "/api/v2.0.0/insults/random/"
PRODUCTION = Production.REST_FRAMEWORK


class ProductionThrottleSettingsTests(APITestCase):
    def test_production_enables_anon_and_user_throttles(self):
        self.assertEqual(
            PRODUCTION["DEFAULT_THROTTLE_CLASSES"],
            [
                "rest_framework.throttling.AnonRateThrottle",
                "rest_framework.throttling.UserRateThrottle",
            ],
        )
        self.assertEqual(
            PRODUCTION["DEFAULT_THROTTLE_RATES"],
            {"anon": "4/minute", "user": "12/minute"},
        )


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
        rates = PRODUCTION["DEFAULT_THROTTLE_RATES"]
        for patcher in (
            patch.object(APIView, "throttle_classes", classes),
            patch.object(SimpleRateThrottle, "THROTTLE_RATES", rates),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _statuses(self, count, token=None, url=CATEGORIES, distinct=True):
        headers = {"HTTP_AUTHORIZATION": f"Token {token}"} if token else {}
        return [
            self.client.get(f"{url}?n={n}" if distinct else url, **headers).status_code
            for n in range(count)
        ]

    def test_anonymous_callers_get_four_requests_a_minute(self):
        self.assertEqual(self._statuses(4), [status.HTTP_200_OK] * 4)

        response = self.client.get(f"{CATEGORIES}?n=over")
        self.assertEqual(response.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertIn("Retry-After", response.headers)

    def test_signed_in_callers_get_twelve_requests_a_minute(self):
        self.assertEqual(
            self._statuses(12, token=self.alice_token), [status.HTTP_200_OK] * 12
        )

        response = self.client.get(
            f"{CATEGORIES}?n=over", HTTP_AUTHORIZATION=f"Token {self.alice_token}"
        )
        self.assertEqual(response.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertIn("Retry-After", response.headers)

    def test_browsers_can_read_retry_after(self):
        # Cross-origin JavaScript only sees response headers outside the CORS
        # safelist when Access-Control-Expose-Headers names them.
        self._statuses(4)

        response = self.client.get(
            f"{CATEGORIES}?n=over", HTTP_ORIGIN="https://yo-momma.io"
        )
        self.assertEqual(response.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertIn("Retry-After", response.headers)
        self.assertIn("Retry-After", response.headers["Access-Control-Expose-Headers"])

    def test_each_signed_in_user_has_their_own_allowance(self):
        self._statuses(13, token=self.alice_token)

        response = self.client.get(
            f"{CATEGORIES}?n=bob", HTTP_AUTHORIZATION=f"Token {self.bob_token}"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_random_insults_are_not_throttled(self):
        for token in (None, self.alice_token):
            with self.subTest(signed_in=bool(token)):
                self.assertEqual(
                    self._statuses(15, token=token, url=RANDOM, distinct=False),
                    [status.HTTP_200_OK] * 15,
                )

    def test_cached_responses_do_not_count(self):
        # One miss is counted; the repeats are answered by the page cache.
        self.assertEqual(self._statuses(10, distinct=False), [status.HTTP_200_OK] * 10)
        self.assertEqual(self._statuses(3), [status.HTTP_200_OK] * 3)

        response = self.client.get(f"{CATEGORIES}?n=over")
        self.assertEqual(response.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
