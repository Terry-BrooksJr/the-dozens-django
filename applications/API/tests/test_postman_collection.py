"""
Tests for the Postman collection at docs/postman/.

Covers:
- the checked-in collection matches a fresh build from schema/schema.yaml, so
  a schema change can't ship without `task postman`
- every schema operation is in the collection exactly once
- requests that take a token (required or optional) inherit the collection's
  token auth, and public ones send none, so a stale token can't block login
- account deletion sends the current password djoser requires
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import yaml
from django.test import SimpleTestCase

ROOT = Path(__file__).resolve().parents[3]
BUILDER = ROOT / "scripts" / "build_postman_collection.py"


def load_builder():
    spec = importlib.util.spec_from_file_location("build_postman_collection", BUILDER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class PostmanCollectionTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.builder = load_builder()
        cls.schema = yaml.safe_load(cls.builder.SCHEMA.read_text())
        cls.collection = json.loads(cls.builder.OUTPUT.read_text())
        cls.requests = {
            (
                item["request"]["method"],
                item["request"]["url"]["raw"].split("?")[0],
            ): item
            for folder in cls.collection["item"]
            if folder["name"] != "GraphQL"
            for item in folder["item"]
        }

    def test_collection_matches_a_fresh_build(self):
        self.assertEqual(
            self.collection,
            self.builder.build_collection(self.schema),
            "docs/postman/ is out of date: run `task postman` and commit the result.",
        )

    def test_every_operation_is_in_the_collection_once(self):
        expected = set()
        for path, operations in self.schema["paths"].items():
            for method in self.builder.METHODS:
                operation = operations.get(method)
                if operation and not operation.get("deprecated"):
                    raw = "{{baseUrl}}" + path.replace("{", ":").replace("}", "")
                    expected.add((method.upper(), raw))
        rest_items = sum(
            len(folder["item"])
            for folder in self.collection["item"]
            if folder["name"] != "GraphQL"
        )
        self.assertEqual(set(self.requests), expected)
        self.assertEqual(
            rest_items, len(expected), "an operation appears more than once"
        )

    def test_token_auth_only_where_the_schema_requires_it(self):
        for path, operations in self.schema["paths"].items():
            for method in self.builder.METHODS:
                operation = operations.get(method)
                if not operation or operation.get("deprecated"):
                    continue
                raw = "{{baseUrl}}" + path.replace("{", ":").replace("}", "")
                request = self.requests[(method.upper(), raw)]["request"]
                with self.subTest(f"{method.upper()} {path}"):
                    if self.builder.accepts_token(operation):
                        self.assertNotIn(
                            "auth", request, "should inherit the token auth"
                        )
                    else:
                        self.assertEqual(request.get("auth"), {"type": "noauth"})

    def test_retrieve_sends_the_token_when_signed_in(self):
        # A signed-in owner can also retrieve their own pending insults.
        request = self.requests[
            ("GET", "{{baseUrl}}/api/v2.0.0/insults/:reference_id/")
        ]["request"]
        self.assertNotIn("auth", request)

    def test_account_deletion_sends_the_current_password(self):
        for raw in ("{{baseUrl}}/auth/users/me/", "{{baseUrl}}/auth/users/:id/"):
            with self.subTest(raw):
                body = self.requests[("DELETE", raw)]["request"]["body"]["raw"]
                self.assertEqual(json.loads(body), {"current_password": "{{password}}"})
