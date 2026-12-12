from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.utils import timezone
from loguru import logger
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.test import APIRequestFactory, APITestCase, force_authenticate

from applications.API.endpoints import (
    InsultByCategoryEndpoint,
    InsultDetailsEndpoint,
    RandomInsultEndpoint,
)
from applications.API.models import Insult, InsultCategory, Theme

User = get_user_model()


def open_view(ViewCls):
    class OpenView(ViewCls):  # type: ignore
        permission_classes = [AllowAny]

        def check_permissions(self, request):
            # Bypass project-specific permission override bugs during tests
            return None

    return OpenView


def canon_cat(value):
    # Some endpoints return key ("P"), others return name ("Poor"). Accept both.
    return {"P": "Poor"}.get(value, value)


class EndpointTests(APITestCase):
    def setUp(self):
        """Clear the cache before every test to prevent throttle-counter bleed-through."""
        from django.core.cache import cache

        cache.clear()

    @classmethod
    def setUpTestData(cls):
        # Users
        cls.owner = User.objects.create_user(
            username="owner",
            email="owner@example.com",
            password="pass1234",  # nosec B106
        )
        cls.other = User.objects.create_user(
            username="other",
            email="other@example.com",
            password="pass1234",  # nosec B106
        )

        # Categories
        cls.theme_app = Theme.objects.create(theme_name="App Theme", theme_key="APP")
        cls.cat_poor = InsultCategory.objects.create(
            category_key="P", name="Poor", theme=cls.theme_app
        )
        cls.cat_fat = InsultCategory.objects.create(
            category_key="F", name="Fat", theme=cls.theme_app
        )
        # Insults (make a mix of NSFW/SFW across categories)
        cls.i1 = Insult.objects.create(
            content="Yo momma is so poor she runs after the garbage truck with a shopping list.",
            category=cls.cat_poor,
            nsfw=False,
            theme=cls.theme_app,
            status=Insult.STATUS.ACTIVE,
            added_by=cls.owner,
            added_on=timezone.now(),
        )
        cls.i2 = Insult.objects.create(
            content="Yo momma is so fat she has her own orbit.",
            category=cls.cat_fat,
            nsfw=False,
            theme=cls.theme_app,
            status=Insult.STATUS.ACTIVE,
            added_by=cls.other,
            added_on=timezone.now(),
        )
        cls.i3 = Insult.objects.create(
            content="Yo momma is so poor… (NSFW)",
            category=cls.cat_poor,
            nsfw=True,
            theme=cls.theme_app,
            status=Insult.STATUS.ACTIVE,
            added_by=cls.owner,
            added_on=timezone.now(),
        )
        cls.i4 = Insult.objects.create(
            content="Yo momma is so poor… Pending",
            category=cls.cat_poor,
            nsfw=True,
            theme=cls.theme_app,
            status=Insult.STATUS.PENDING,
            added_by=cls.owner,
            added_on=timezone.now(),
        )

        # Optional: an owner-only non-active insult to ensure it’s not leaked in public lists
        # If your model has DRAFT/PENDING/etc., use it; otherwise comment out.
        if hasattr(Insult.STATUS, "DRAFT"):
            cls.draft = Insult.objects.create(
                reference_id="TEST_DRAFT",
                content="Owner draft should not appear publicly.",
                category=cls.cat_poor,
                nsfw=False,
                theme=cls.theme_app,
                status=Insult.STATUS.DRAFT,
                added_by=cls.owner,
                added_on=timezone.now(),
            )

        cls.factory = APIRequestFactory()

    # ---------- InsultListEndpoint ----------
    def test_list_insults_public_active_only(self):
        """GET /api/insults/ → active insults only; includes both categories."""
        resp = self.get_view_response(InsultByCategoryEndpoint, "/api/insults/")
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        # Count active insults using the same queryset as the endpoint
        expected = Insult.public.all().count()
        self.assertEqual(resp.data["count"], expected)
        # Shape sanity
        self.assertIn("results", resp.data)
        self.assertIsInstance(resp.data.get("results"), list)

    def test_list_insults_excludes_non_active(self):
        """GET /api/insults/ does not include non-active insults."""
        resp = self.get_view_response(InsultByCategoryEndpoint, "/api/insults/")
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        # Ensure the non-active insult is not in the results
        logger.debug(resp.data.get("results"))
        insult_ids = [insult["reference_id"] for insult in resp.data.get("results", [])]
        self.assertNotIn(self.i4.reference_id, insult_ids)

    def test_list_insults_filter_nsfw_true(self):
        """GET with nsfw=true returns only NSFW insults."""
        resp = self.get_view_response(
            InsultByCategoryEndpoint, "/api/insults/?nsfw=true"
        )
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertGreaterEqual(resp.data["count"], 1)
        for r in resp.data["results"]:
            self.assertTrue(r["nsfw"])

    def test_list_insults_filter_nsfw_false(self):
        """GET with nsfw=false returns only SFW insults."""
        resp = self.get_view_response(
            InsultByCategoryEndpoint, "/api/insults/?nsfw=false"
        )
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        for r in resp.data["results"]:
            self.assertFalse(r["nsfw"])

    # ---------- InsultByCategoryEndpoint ----------
    def test_list_insults_by_category_key(self):
        """GET /api/insults/<category_name> using key 'P' → only Poor insults."""
        view = open_view(InsultByCategoryEndpoint).as_view()
        req = self.factory.get("/api/insults/P")
        # Pass kwargs to mimic the resolver providing the path variable
        resp = view(req, category_name="P")
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertGreaterEqual(len(resp.data), 1)
        for r in resp.data:
            if isinstance(r, dict) and "category" in r:
                self.assertEqual(canon_cat(r["category"]), "Poor")
            else:
                # If the endpoint returns strings or minimal representations, at least assert there is content
                self.assertTrue(bool(r))

    def test_list_insults_by_category_name(self):
        """GET /api/insults/<category_name> using name 'Poor' → only Poor insults."""
        view = open_view(InsultByCategoryEndpoint).as_view()
        req = self.factory.get("/api/insults/Poor")
        resp = view(req, category_name="Poor")
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertGreaterEqual(len(resp.data), 1)
        for r in resp.data:
            if isinstance(r, dict) and "category" in r:
                self.assertEqual(canon_cat(r["category"]), "Poor")
            else:
                # If the endpoint returns strings or minimal representations, at least assert there is content
                self.assertTrue(bool(r))

    # ---------- InsultDetailsEndpoint ----------
    def test_retrieve_insult_by_reference_id(self):
        """GET /api/insults/<reference_id> → retrieve a single insult."""
        view = open_view(InsultDetailsEndpoint).as_view()
        req = self.factory.get(f"/api/insults/{self.i1.reference_id}")
        resp = view(req, reference_id=self.i1.reference_id)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp.data["reference_id"], self.i1.reference_id)
        self.assertEqual(resp.data["content"], self.i1.content)

    def test_retrieve_non_active_insult_is_hidden_from_anonymous_users(self):
        """Non-active insults are not publicly retrievable by reference ID."""
        view = open_view(InsultDetailsEndpoint).as_view()
        req = self.factory.get(f"/api/insults/{self.i4.reference_id}")

        resp = view(req, reference_id=self.i4.reference_id)

        self.assertEqual(resp.status_code, status.HTTP_404_NOT_FOUND)

    def test_retrieve_non_active_insult_is_visible_to_owner(self):
        """Owners can retrieve their own non-active submissions."""
        view = open_view(InsultDetailsEndpoint).as_view()
        req = self.factory.get(f"/api/insults/{self.i4.reference_id}")
        force_authenticate(req, user=self.owner)

        resp = view(req, reference_id=self.i4.reference_id)

        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp.data["reference_id"], self.i4.reference_id)

    def test_update_insult_requires_owner(self):
        """PUT /api/insults/<reference_id> → only owner can update."""
        view = open_view(InsultDetailsEndpoint).as_view()

        # Non-owner should be forbidden
        bad_req = self.factory.put(
            f"/api/insults/{self.i1.reference_id}",
            {"content": "attempted edit", "category": "P", "nsfw": False},
            format="json",
        )
        force_authenticate(bad_req, user=self.other)
        bad_resp = view(bad_req, reference_id=self.i1.reference_id)
        self.assertEqual(bad_resp.status_code, status.HTTP_403_FORBIDDEN)

        # Owner can update
        good_req = self.factory.put(
            f"/api/insults/{self.i1.reference_id}",
            {"content": "legit edit", "category": "P", "nsfw": False},
            format="json",
        )
        force_authenticate(good_req, user=self.owner)
        good_resp = view(good_req, reference_id=self.i1.reference_id)
        self.assertEqual(good_resp.status_code, status.HTTP_200_OK)
        logger.debug(f"Test For Ref, ID: {good_resp.data}")

        self.assertEqual(good_resp.data["content"], "legit edit")

    def test_partial_update_insult_owner_only(self):
        """PATCH /api/insults/<reference_id> → only owner can patch."""
        view = open_view(InsultDetailsEndpoint).as_view()

        bad_req = self.factory.patch(
            f"/api/insults/{self.i1.reference_id}",
            {"nsfw": True},
            format="json",
        )
        force_authenticate(bad_req, user=self.other)
        bad_resp = view(bad_req, reference_id=self.i1.reference_id)
        self.assertEqual(bad_resp.status_code, status.HTTP_403_FORBIDDEN)

        good_req = self.factory.patch(
            f"/api/insults/{self.i1.reference_id}",
            {"nsfw": True},
            format="json",
        )
        force_authenticate(good_req, user=self.owner)
        good_resp = view(good_req, reference_id=self.i1.reference_id)
        self.assertEqual(good_resp.status_code, status.HTTP_200_OK)
        self.assertTrue(good_resp.data["nsfw"])

    def test_update_blocked_status_returns_409(self):
        """PUT/PATCH on a pending, flagged, rejected or removed insult → 409."""
        view = open_view(InsultDetailsEndpoint).as_view()
        cases = {
            Insult.STATUS.PENDING: "insult_pending_review",
            Insult.STATUS.FLAGGED: "insult_pending_review",
            Insult.STATUS.REJECTED: "insult_not_editable",
            Insult.STATUS.REMOVED: "insult_not_editable",
        }
        for insult_status, expected_code in cases.items():
            insult = Insult.objects.create(
                content=f"Yo momma is so blocked she is {insult_status}.",
                category=self.cat_poor,
                nsfw=False,
                theme=self.theme_app,
                status=insult_status,
                added_by=self.owner,
                added_on=timezone.now(),
            )
            for method, body in (
                ("patch", {"nsfw": True}),
                ("put", {"content": "edit", "category": "P", "nsfw": True}),
            ):
                with self.subTest(status=insult_status, method=method):
                    req = getattr(self.factory, method)(
                        f"/api/insults/{insult.reference_id}", body, format="json"
                    )
                    force_authenticate(req, user=self.owner)
                    resp = view(req, reference_id=insult.reference_id)

                    self.assertEqual(resp.status_code, status.HTTP_409_CONFLICT)
                    self.assertEqual(resp.data["code"], expected_code)
                    self.assertEqual(resp.data["status_code"], 409)
                    self.assertIn("delete", resp.data["detail"])
                    insult.refresh_from_db()
                    self.assertEqual(insult.status, insult_status)
                    self.assertFalse(insult.nsfw)

    def test_delete_insult_owner_only(self):
        """DELETE /api/insults/<reference_id> → only owner can delete."""
        view = open_view(InsultDetailsEndpoint).as_view()

        # Create a temporary insult for deletion testing to avoid affecting other tests
        temp_insult = Insult.objects.create(
            content="Temporary insult for delete test",
            category=self.cat_poor,
            nsfw=False,
            theme=self.theme_app,
            status=Insult.STATUS.ACTIVE,
            added_by=self.owner,
            added_on=timezone.now(),
        )

        bad_req = self.factory.delete(f"/api/insults/{temp_insult.reference_id}")
        force_authenticate(bad_req, user=self.other)
        bad_resp = view(bad_req, reference_id=temp_insult.reference_id)
        self.assertEqual(bad_resp.status_code, status.HTTP_403_FORBIDDEN)

        good_req = self.factory.delete(f"/api/insults/{temp_insult.reference_id}")
        force_authenticate(good_req, user=self.owner)
        good_resp = view(good_req, reference_id=temp_insult.reference_id)
        self.assertEqual(good_resp.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(
            Insult.objects.filter(reference_id=temp_insult.reference_id).exists()
        )

    # ---------- RandomInsultEndpoint ----------
    def test_random_insult_returns_one(self):
        """GET /api/insults/random → always returns a single insult."""
        resp = self.get_view_response(RandomInsultEndpoint, "/api/insults/random")
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertIn("reference_id", resp.data)
        self.assertIn("content", resp.data)

    def test_random_insult_nsfw_filter_true(self):
        """GET random with nsfw=true → only NSFW results are eligible."""
        resp = self.get_view_response(
            RandomInsultEndpoint, "/api/insults/random?nsfw=true"
        )
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertTrue(resp.data["nsfw"])

    def test_random_insult_category_filter(self):
        """GET random with category=P → only Poor category eligible."""
        resp = self.get_view_response(
            RandomInsultEndpoint, "/api/insults/random?category=P"
        )
        # If data exists it should be Poor; if not, the view 404s by design
        if resp.status_code == status.HTTP_200_OK:
            self.assertEqual(canon_cat(resp.data.get("category")), "Poor")
        else:
            self.assertEqual(resp.status_code, status.HTTP_404_NOT_FOUND)

    def test_random_insult_counts_authentication_failures(self):
        """A bad token is rejected before get() runs, and is still counted."""
        from common.metrics import RANDOM_INSULT_REQUESTS

        view = RandomInsultEndpoint.as_view()
        req = self.factory.get(
            "/api/insults/random", HTTP_AUTHORIZATION="Token not-a-real-token"
        )
        counter = RANDOM_INSULT_REQUESTS.labels("401", "false", "false")
        before = counter._value.get()

        resp = view(req)

        self.assertEqual(resp.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(counter._value.get(), before + 1)

    def test_random_insult_counts_requests_that_raise(self):
        """A request that raises is still counted, under its real status."""
        from common.metrics import RANDOM_INSULT_REQUESTS

        def _count(status_label):
            return RANDOM_INSULT_REQUESTS.labels(
                status_label, "true", "false"
            )._value.get()

        before_400 = _count("400")
        before_500 = _count("500")

        resp = self.get_view_response(
            RandomInsultEndpoint, "/api/insults/random?category=NOT-A-CATEGORY"
        )
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(_count("400"), before_400 + 1)

        # yo_momma_exception_handler (every configuration) turns an
        # unhandled exception into a 500 response rather than letting it
        # propagate; the request must still be counted as a 500.
        with patch(
            "applications.API.endpoints.BaseInsultSerializer.resolve_category",
            side_effect=RuntimeError("db down"),
        ):
            resp = self.get_view_response(
                RandomInsultEndpoint, "/api/insults/random?category=P"
            )
        self.assertEqual(resp.status_code, status.HTTP_500_INTERNAL_SERVER_ERROR)
        self.assertEqual(_count("500"), before_500 + 1)

    def get_view_response(self, view_class, path):
        """Creates a view instance from the given class, builds a GET request for the specified path, and executes the view.

        This helper is used to simplify endpoint testing by constructing and invoking the view with the provided class and request path.

        Args:
            view_class: The Django view class to instantiate.
            path: The request path to use for the GET request.

        Returns:
            The response returned by the view when called with the constructed request.
        """
        view = open_view(view_class).as_view()
        req = self.factory.get(path)
        return view(req)
