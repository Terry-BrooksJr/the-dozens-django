"""
applications.API.pagination

Page-number paginators whose OpenAPI schemas describe what the API returns.

drf-spectacular builds each paginated list response from the paginator's
``get_paginated_response_schema``, and wraps every response example in that
envelope, filling ``count``/``next``/``previous`` from the schema's
``example`` values. DRF's defaults are placeholders
(``http://api.example.org/accounts/?page=4``); these subclasses replace them
with values shaped like this API's real responses.

Paging behaviour is unchanged: the page size still comes from
``REST_FRAMEWORK["PAGE_SIZE"]`` and the ``page`` query parameter.
"""

from __future__ import annotations

from rest_framework.pagination import PageNumberPagination

_API_ROOT = "https://api.yo-momma.io/api/v2.0.0/"


class DozensPageNumberPagination(PageNumberPagination):
    """``PageNumberPagination`` with realistic schema examples.

    The example is page 2 of the endpoint at ``example_path``: DRF links page
    1 without a ``page`` parameter, so ``previous`` is the bare URL.
    """

    example_path = "insults/"

    def get_paginated_response_schema(self, schema):
        """Return DRF's envelope schema with this API's example values."""
        response_schema = super().get_paginated_response_schema(schema)
        properties = response_schema["properties"]
        url = f"{_API_ROOT}{self.example_path}"
        properties["count"]["example"] = 34
        properties["next"]["example"] = f"{url}?page=3"
        properties["previous"]["example"] = url
        return response_schema


class MyInsultsPagination(DozensPageNumberPagination):
    """Paginator for ``GET /api/v2.0.0/insults/me/``."""

    example_path = "insults/me/"


class InsultListPagination(DozensPageNumberPagination):
    """Paginator for the insult list endpoints.

    Their ``list()`` adds ``total_count`` and ``timestamp`` (from the bulk
    cache metadata) to every page, so the schema documents both.
    """

    def get_paginated_response_schema(self, schema):
        """Add the ``total_count`` and ``timestamp`` the insult lists return."""
        response_schema = super().get_paginated_response_schema(schema)
        response_schema["properties"].update(
            {
                "total_count": {
                    "type": "integer",
                    "description": "Number of insults matching the filters.",
                    "example": 34,
                },
                "timestamp": {
                    "type": "string",
                    "format": "date-time",
                    "description": "When this result set was built (it may be served from cache).",
                    "example": "2026-10-16T10:04:39.652156+00:00",
                },
            }
        )
        return response_schema
