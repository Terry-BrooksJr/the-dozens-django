"""
Tests for the generated OpenAPI schema.

Covers:
- the schema generates and validates with no drf-spectacular warnings
- every operation has a summary, a description and a tag declared in
  SPECTACULAR_SETTINGS["TAGS"]
- every path parameter appears in its path template, with no duplicates
- documented responses match what selected endpoints actually return
- examples match real response shapes (single-level pages, public insult
  fields, no deprecated routes) and auth/parameters are documented
- every v2 operation that can be throttled documents 429, and no other does
- category names in response examples are lowercase, as they are stored
"""

from __future__ import annotations

import re
import tempfile
from pathlib import Path

import yaml
from django.conf import settings
from django.core.management import call_command
from django.test import SimpleTestCase
from django.urls import resolve
from rest_framework.views import APIView


class OpenApiSchemaTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "schema.yaml"
            # --fail-on-warn turns any drf-spectacular warning into an error.
            call_command(
                "spectacular", "--validate", "--fail-on-warn", "--file", str(out)
            )
            cls.schema = yaml.safe_load(out.read_text())
        cls.operations = {
            (method.upper(), path): op
            for path, ops in cls.schema["paths"].items()
            for method, op in ops.items()
        }

    def test_every_operation_is_documented(self):
        declared = {t["name"] for t in settings.SPECTACULAR_SETTINGS["TAGS"]}
        for key, op in self.operations.items():
            with self.subTest(operation=key):
                self.assertTrue(op.get("summary"), "missing summary")
                self.assertTrue(op.get("description"), "missing description")
                self.assertTrue(op.get("tags"), "missing tag")
                self.assertLessEqual(set(op["tags"]), declared)

    def test_token_auth_scheme_is_defined(self):
        # Swagger UI only shows its Authorize button for defined schemes.
        scheme = self.schema["components"]["securitySchemes"]["TokenAuth"]
        self.assertEqual(scheme["type"], "apiKey")
        self.assertEqual(scheme["in"], "header")
        self.assertEqual(scheme["name"], "Authorization")

    def test_path_params_match_the_path_template(self):
        # drf-spectacular appends extend_schema parameters down the MRO, so a
        # subclass of a decorated view can inherit path params its route lacks.
        for (method, path), op in self.operations.items():
            params = op.get("parameters", [])
            with self.subTest(operation=(method, path)):
                self.assertEqual(
                    {p["name"] for p in params if p["in"] == "path"},
                    set(re.findall(r"{(\w+)}", path)),
                )
                names = [p["name"] for p in params]
                self.assertEqual(len(names), len(set(names)), "duplicate parameter")

    def test_updates_document_200_with_the_insult(self):
        for method in ("PUT", "PATCH"):
            with self.subTest(method=method):
                op = self.operations[(method, "/api/v2.0.0/insults/{reference_id}/")]
                self.assertIn("200", op["responses"])
                self.assertNotIn("204", op["responses"])

    def test_djoser_post_actions_document_204(self):
        for path in (
            "/auth/users/set_password/",
            "/auth/users/reset_password/",
            "/auth/users/reset_password_confirm/",
        ):
            with self.subTest(path=path):
                responses = self.operations[("POST", path)]["responses"]
                self.assertIn("204", responses)
                self.assertNotIn("200", responses)

    def test_disabled_djoser_actions_are_not_documented(self):
        for method, path in (
            ("GET", "/auth/users/"),
            ("POST", "/auth/users/activation/"),
            ("POST", "/auth/users/resend_activation/"),
            ("POST", "/auth/users/set_username/"),
            ("POST", "/auth/users/reset_username/"),
            ("POST", "/auth/users/reset_username_confirm/"),
        ):
            with self.subTest(operation=(method, path)):
                self.assertNotIn((method, path), self.operations)

    def test_unknown_category_is_documented_as_400(self):
        for path in (
            "/api/v2.0.0/insults/",
            "/api/v2.0.0/insults/random/",
            "/api/v2.0.0/categories/{category_name}/insults/",
        ):
            with self.subTest(path=path):
                self.assertIn("400", self.operations[("GET", path)]["responses"])

    def _examples(self, method, path, code="200"):
        content = self.operations[(method, path)]["responses"][code]["content"]
        return content["application/json"].get("examples", {})

    def test_list_examples_are_one_page_of_insult_objects(self):
        # drf-spectacular wraps list examples in the page envelope itself; a
        # page-shaped example would end up nested inside "results".
        for path in (
            "/api/v2.0.0/insults/",
            "/api/v2.0.0/categories/{category_name}/insults/",
            "/api/v2.0.0/insults/me/",
        ):
            examples = self._examples("GET", path)
            self.assertTrue(examples, f"{path} has no example")
            for name, example in examples.items():
                with self.subTest(path=path, example=name):
                    results = example["value"]["results"]
                    self.assertTrue(results)
                    for item in results:
                        self.assertIsInstance(item, dict)
                        self.assertIn("reference_id", item)
                        self.assertNotIn("results", item)

    def test_insult_examples_use_the_public_insult_fields(self):
        public_fields = {
            "content",
            "reference_id",
            "category",
            "nsfw",
            "status",
            "added",
            "by",
        }
        for method, path in (
            ("GET", "/api/v2.0.0/insults/random/"),
            ("GET", "/api/v2.0.0/insults/{reference_id}/"),
        ):
            for name, example in self._examples(method, path).items():
                with self.subTest(path=path, example=name):
                    self.assertEqual(set(example["value"]), public_fields)

    def test_insult_lists_document_total_count_and_timestamp(self):
        page = self.schema["components"]["schemas"]["PaginatedOptimizedInsultList"]
        self.assertIn("total_count", page["properties"])
        self.assertIn("timestamp", page["properties"])

    def test_my_insults_requires_a_token(self):
        op = self.operations[("GET", "/api/v2.0.0/insults/me/")]
        self.assertEqual(op.get("security"), [{"TokenAuth": []}])

    def test_reference_ids_documents_search(self):
        op = self.operations[("GET", "/api/v2.0.0/insults/reference-ids/")]
        self.assertIn("search", {p["name"] for p in op.get("parameters", [])})

    def test_throttled_operations_document_429(self):
        # A view that doesn't set its own throttle_classes inherits
        # APIView's list, which Production fills with the anon and user
        # throttles, so it can answer 429. Tests run with throttling off,
        # so compare identity rather than contents.
        for (method, path), op in self.operations.items():
            if not path.startswith("/api/v2.0.0/"):
                continue
            view = resolve(re.sub(r"{\w+}", "x", path)).func.cls
            throttled = view.throttle_classes is APIView.throttle_classes
            with self.subTest(operation=(method, path), view=view.__name__):
                self.assertEqual("429" in op["responses"], throttled)

    def test_response_examples_use_lowercase_category_names(self):
        def categories(value):
            if isinstance(value, dict):
                for key, item in value.items():
                    if key == "category" and isinstance(item, str):
                        yield item
                    else:
                        yield from categories(item)
            elif isinstance(value, list):
                for item in value:
                    yield from categories(item)

        for (method, path), op in self.operations.items():
            for code, response in op["responses"].items():
                for media in response.get("content", {}).values():
                    for name, example in media.get("examples", {}).items():
                        for category in categories(example["value"]):
                            with self.subTest(
                                operation=(method, path, code), example=name
                            ):
                                self.assertEqual(category, category.lower())

    def test_examples_do_not_point_at_deprecated_routes(self):
        legacy = re.compile(r"/api/(insults|insult|categories)/")
        for (method, path), op in self.operations.items():
            for code, response in op["responses"].items():
                for media in response.get("content", {}).values():
                    for name, example in media.get("examples", {}).items():
                        with self.subTest(operation=(method, path, code), example=name):
                            self.assertIsNone(legacy.search(str(example["value"])))


class DocsRoutesNotCachedTests(SimpleTestCase):
    """The schema and docs pages are rebuilt on every request, never page-cached."""

    def test_schema_and_docs_pages_are_never_cached(self):
        from django.core.cache import cache
        from django.test import Client

        cache.clear()
        client = Client()
        for path in ("/api/schema/", "/api/swagger/", "/api/redoc/"):
            with self.subTest(path=path):
                response = client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertIn("no-store", response["Cache-Control"])


class DocsRoutesNotThrottledTests(SimpleTestCase):
    """Each docs page load is two requests, so the docs routes are never throttled."""

    def test_schema_and_docs_routes_have_no_throttles(self):
        from django.urls import resolve

        for path in ("/api/schema/", "/api/swagger/", "/api/redoc/"):
            with self.subTest(path=path):
                func = resolve(path).func
                view = func.view_class(**func.view_initkwargs)
                self.assertEqual(view.get_throttles(), [])
