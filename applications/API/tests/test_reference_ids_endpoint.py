"""
Tests for GET /api/v2.0.0/insults/reference-ids/.

Covers:
- only active insults are listed, in reference-ID order, in pages of 10
- ``?search=`` keeps IDs containing the text, ignoring case and whitespace
- a search that matches nothing returns an empty page, not an error
- an empty ``?search=`` lists every ID
- the deprecated ``/insults/reference-ids/`` alias still returns the full list
"""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.core.cache import cache
from rest_framework import status
from rest_framework.test import APITestCase

from applications.API.models import Insult, InsultCategory, Theme

User = get_user_model()

URL = "/api/v2.0.0/insults/reference-ids/"


class ReferenceIdsEndpointTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        user = User.objects.create_user(
            username="refid_user",
            email="refid@example.com",
            password="pw12345",  # nosec B106
        )
        theme = Theme.objects.create(theme_key="RID", theme_name="Reference IDs")
        category = InsultCategory.objects.create(
            category_key="RI", name="refid", theme=theme
        )
        cls.active = [
            Insult.objects.create(
                content=f"Yo momma is so listed she is number {n}.",
                category=category,
                nsfw=False,
                added_by=user,
                status=Insult.STATUS.ACTIVE,
            )
            for n in range(12)
        ]
        cls.pending = Insult.objects.create(
            content="Yo momma is so pending she is still waiting.",
            category=category,
            nsfw=False,
            added_by=user,
            status=Insult.STATUS.PENDING,
        )
        # Ordered by the database, as the endpoint is: Postgres collation can
        # order mixed-case IDs differently from Python's sorted().
        cls.active_ids = list(
            Insult.objects.filter(pk__in=[i.pk for i in cls.active])
            .order_by("reference_id")
            .values_list("reference_id", flat=True)
        )

    def setUp(self):
        cache.clear()

    def test_lists_active_ids_alphabetically_in_pages_of_ten(self):
        response = self.client.get(URL)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], len(self.active_ids))
        self.assertEqual(response.data["results"], self.active_ids[:10])
        self.assertIsNotNone(response.data["next"])

    def test_pending_insults_are_not_listed(self):
        pending_id = Insult.objects.get(pk=self.pending.pk).reference_id

        response = self.client.get(URL, {"search": pending_id})

        self.assertEqual(response.data["results"], [])

    def test_search_matches_part_of_an_id_ignoring_case(self):
        target = self.active_ids[3]
        fragment = target.split("_", 1)[1].lower()  # the encoded half, lowercased

        response = self.client.get(URL, {"search": f"  {fragment}  "})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn(target, response.data["results"])
        expected = [rid for rid in self.active_ids if fragment in rid.lower()]
        self.assertEqual(response.data["results"], expected[:10])

    def test_search_with_no_match_returns_an_empty_page(self):
        response = self.client.get(URL, {"search": "NO-SUCH-ID"})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 0)
        self.assertEqual(response.data["results"], [])

    def test_blank_search_lists_every_id(self):
        response = self.client.get(URL, {"search": "   "})

        self.assertEqual(response.data["count"], len(self.active_ids))

    def test_deprecated_alias_still_returns_the_full_list(self):
        response = self.client.get("/insults/reference-ids/")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response["Deprecation"], "true")
        self.assertCountEqual(response.json()["reference_ids"], self.active_ids)
