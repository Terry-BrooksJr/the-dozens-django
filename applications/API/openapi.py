"""
applications.API.openapi
~~~~~~~~~~~~~~~~~~~~~~~~

Shared OpenAPI building blocks (parameters and example payloads) for the
``@extend_schema_view`` declarations on the API views.

Examples mirror real responses: list/detail/random insults are serialized by
``OptimizedInsultSerializer`` (``added``/``by`` and a status code), create
responses come from ``CreateInsultSerializer`` (``added_by``/``added_on`` and
a status label), and ``/insults/me/`` uses ``MyInsultSerializer`` (status
label plus moderation fields). Category names are stored lowercase. Keep them
in sync with the serializers.

drf-spectacular wraps the example of a paginated list response in the
paginator's envelope itself (see ``applications.API.pagination``), so list
examples here are a single item, never a whole page.
"""

from __future__ import annotations

from drf_spectacular.utils import (
    OpenApiExample,
    OpenApiParameter,
    OpenApiResponse,
    OpenApiTypes,
)
from rest_framework import status

from applications.API.errors import StandardErrorResponses

# ---------------------------------------------------------------------------
# Parameters
# ---------------------------------------------------------------------------
REFERENCE_ID_PARAM = OpenApiParameter(
    name="reference_id",
    type=OpenApiTypes.STR,
    location=OpenApiParameter.PATH,
    description=(
        "The insult's public reference ID: a prefix (`GIGGLE`, `CHUCKLE`, "
        "`SNORT`, `SNICKER` or `CACKLE`), an underscore and an encoded number, "
        "e.g. `SNORT_MQ==`."
    ),
)

CATEGORY_NAME_PARAM = OpenApiParameter(
    name="category_name",
    type=OpenApiTypes.STR,
    location=OpenApiParameter.PATH,
    description="Category key (e.g. `P`) or name (e.g. `Poor`); case-insensitive.",
)

CATEGORY_QUERY_PARAM = OpenApiParameter(
    name="category",
    type=OpenApiTypes.STR,
    location=OpenApiParameter.QUERY,
    required=False,
    description=(
        "Category key (e.g. `P`) or name (e.g. `Poor`), case-insensitive. "
        "An unknown category returns `400`."
    ),
)

NSFW_QUERY_PARAM = OpenApiParameter(
    name="nsfw",
    type=OpenApiTypes.BOOL,
    location=OpenApiParameter.QUERY,
    required=False,
    description=(
        "Filter explicit content: `true` returns only NSFW insults, `false` only "
        "SFW ones. Omit it to include both."
    ),
)

REFERENCE_ID_SEARCH_PARAM = OpenApiParameter(
    name="search",
    type=OpenApiTypes.STR,
    location=OpenApiParameter.QUERY,
    required=False,
    description=(
        "Only return reference IDs containing this text, case-insensitive "
        "(e.g. `giggle` or `Mg==`), still in alphabetical order. Use it for "
        "autocomplete instead of downloading every page. Omit it to list "
        "every ID."
    ),
)

# ---------------------------------------------------------------------------
# Example payloads
# ---------------------------------------------------------------------------
INSULT = {
    "content": "Yo momma is so fat she needs two time zones.",
    "reference_id": "SNORT_MQ==",
    "category": "fat",
    "nsfw": False,
    "status": "A",
    "added": "2 days ago",
    "by": "Mike R.",
}

INSULT_POOR = {
    "content": "Yo momma is so poor she can't even pay attention.",
    "reference_id": "GIGGLE_Mg==",
    "category": "poor",
    "nsfw": False,
    "status": "A",
    "added": "3 weeks ago",
    "by": "Linda P.",
}

CREATED_INSULT = {
    "reference_id": "GIGGLE_Mw==",
    "category": "fat",
    "content": "Yo momma is so slow she got a speeding ticket in 2031.",
    "nsfw": False,
    "status": "Pending - New",
    "added_by": "Mike R.",
    # added_on is a timestamp, humanized: a just-created insult reads "just now".
    "added_on": "just now",
}

USER_CONTENT_INSULT = {
    "reference_id": "GIGGLE_Mw==",
    "category": "fat",
    "content": "Yo momma is so slow she got a speeding ticket in 2031.",
    "status": "Pending - New",
    "reports_count": 0,
    "nsfw": False,
    "is_admin_modified": False,
    "modified_content": None,
    "reviewer_notes": None,
    "theme": "Weight & Size",
    "last_modified": "2026-10-16T10:04:39.652156-05:00",
}


INSULT_EXAMPLE = OpenApiExample("Insult", value=INSULT, response_only=True)

# List examples: one item each; drf-spectacular adds the page envelope.
INSULT_LIST_EXAMPLE = OpenApiExample(
    "Page of insults", value=INSULT, response_only=True
)
POOR_INSULT_LIST_EXAMPLE = OpenApiExample(
    "Page of insults in a category", value=INSULT_POOR, response_only=True
)
USER_CONTENT_LIST_EXAMPLE = OpenApiExample(
    "Page of my insults", value=USER_CONTENT_INSULT, response_only=True
)

CREATED_INSULT_EXAMPLE = OpenApiExample(
    "Created insult", value=CREATED_INSULT, response_only=True
)

CREATE_INSULT_REQUEST_EXAMPLE = OpenApiExample(
    "New insult",
    value={
        "content": "Yo momma is so slow she got a speeding ticket in 2031.",
        "category": "F",
        "nsfw": False,
    },
    request_only=True,
)

# PATCH sends only the fields to change; the serializer's own example is a
# full replacement, which suits PUT.
PARTIAL_UPDATE_INSULT_REQUEST_EXAMPLE = OpenApiExample(
    "Mark as NSFW",
    value={"nsfw": True},
    request_only=True,
)

# Error bodies below are what the Production exception handler
# (applications.API.errors.yo_momma_exception_handler) returns.
UNKNOWN_CATEGORY_EXAMPLE = OpenApiExample(
    "Unknown category",
    value={
        "detail": (
            "Yo momma sent a request so messy neither server nor Jerry Springer "
            "would touch it."
        ),
        "code": "bad_request",
        "status_code": 400,
        "errors": [
            "Category 'NOPE' not found. Please provide a valid category key or name."
        ],
    },
    response_only=True,
)

INSULT_VALIDATION_ERROR_EXAMPLE = OpenApiExample(
    "Invalid insult",
    value={
        "detail": (
            "Yo momma sent a request so messy neither server nor Jerry Springer "
            "would touch it."
        ),
        "code": "bad_request",
        "status_code": 400,
        "errors": {
            "category": ["This field is required."],
            "content": ["This field may not be blank."],
        },
    },
    response_only=True,
)

UNAUTHORIZED_REQUEST_EXAMPLE = OpenApiExample(
    "UnAuthorized Request",
    value={
        "detail": "Yo momma so unknown, the server said 'New phone, who this?'",
        "code": "authentication_failed",
        "status_code": 401,
        "errors": "Authentication credentials were not provided.",
    },
    response_only=True,
)

# ---------------------------------------------------------------------------
# Responses
# ---------------------------------------------------------------------------
UNKNOWN_CATEGORY = OpenApiResponse(
    description="Unknown category key or name.",
    examples=[UNKNOWN_CATEGORY_EXAMPLE],
)

INVALID_PAGE = OpenApiResponse(
    description="`page` is past the last page (filters that match nothing return `200` with no results)."
)

INVALID_INSULT = OpenApiResponse(
    description="Invalid or missing insult fields.",
    examples=[INSULT_VALIDATION_ERROR_EXAMPLE],
)
UNAUTHORIZED_REQUEST = OpenApiResponse(
    description="Submitted a request that required a Auth Token in Headers `Authorization` field."
)


def public_list_responses(*, throttled: bool = True) -> dict:
    """Error responses of the public, paginated insult list endpoints."""
    responses = {
        status.HTTP_400_BAD_REQUEST: UNKNOWN_CATEGORY,
        status.HTTP_404_NOT_FOUND: INVALID_PAGE,
        status.HTTP_500_INTERNAL_SERVER_ERROR: StandardErrorResponses.INTERNAL_SERVER_ERROR,
    }
    if throttled:
        responses[status.HTTP_429_TOO_MANY_REQUESTS] = (
            StandardErrorResponses.RATE_LIMIT_EXCEEDED
        )
    return responses
