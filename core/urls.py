"""
Root URL configuration for thedozens project.
"""

import contextlib
import hmac

from django.conf import settings
from django.contrib import admin
from django.http import HttpResponseForbidden
from django.urls import include, path, re_path
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.generic.base import RedirectView
from django_prometheus.exports import ExportToDjangoView
from rest_framework.routers import DefaultRouter

import applications.API.urls as API_URLS
import applications.graphQL.urls as GRAPHQL_URL
from applications.API.auth.auth_endpoints import (
    AccountViewSet,
    TokenCreateView,
    TokenDestroyView,
)
from applications.frontend.views import (
    LandingPageView,
    PasswordResetPageView,
    ReportJokeView,
    StatusPageView,
    get_reference_ids,
    page_not_found_view,
)
from common.deprecation import deprecated_route
from common.prometheus_multiproc import collection_lock
from core.admin_view import grafana_dashboard_view


class _AccountRouter(DefaultRouter):
    """DefaultRouter that also skips standard actions set to ``None``.

    DRF only checks ``hasattr`` for list/create/retrieve/etc., so
    ``list = None`` alone would still route ``GET /auth/users/`` to ``None``.
    """

    def get_method_map(self, viewset, method_map):
        """Drop methods whose action is disabled on the viewset."""
        return {
            method: action
            for method, action in super().get_method_map(viewset, method_map).items()
            if getattr(viewset, action) is not None
        }


# Replaces include("djoser.urls"): same "user" route names, but registers
# AccountViewSet so the actions it disables have no routes.
_account_router = _AccountRouter()
_account_router.register("users", AccountViewSet, basename="user")


@csrf_exempt
@never_cache
def metrics_view(request):
    """Serve Prometheus metrics only to requests bearing the correct scrape token.

    Prometheus must send:
        Authorization: Bearer <METRICS_SCRAPE_TOKEN>

    The token is compared with hmac.compare_digest to prevent timing attacks.
    Set METRICS_SCRAPE_TOKEN in Doppler; if unset the endpoint is always denied.
    CSRF-exempt because auth is header-only (no cookies), so CSRF doesn't apply.
    never_cache because UpdateCacheMiddleware would otherwise store each
    scrape for CACHE_MIDDLEWARE_SECONDS and replay that stale snapshot.
    """
    expected = getattr(settings, "METRICS_SCRAPE_TOKEN", "")
    if not expected:
        return HttpResponseForbidden()

    auth_header = request.META.get("HTTP_AUTHORIZATION", "")
    scheme, _, provided = auth_header.partition(" ")

    if scheme.lower() != "bearer" or not provided:
        return HttpResponseForbidden()

    if not hmac.compare_digest(provided.strip(), expected):
        return HttpResponseForbidden()

    # Shared lock: gunicorn's child_exit compaction (exclusive) must not
    # delete or merge worker files while this scrape is reading them.
    with collection_lock():
        return ExportToDjangoView(request)


urlpatterns = [
    path("", LandingPageView.as_view(), name="landing"),
    path("status/", StatusPageView.as_view(), name="status"),
    path("graphql/", include(GRAPHQL_URL)),
    # Exact "/graphql" too: APPEND_SLASH can't redirect a POST without losing its body.
    path("graphql", GRAPHQL_URL.graphql_api_view),
    path(
        "ops-gateway/observability/",
        admin.site.admin_view(grafana_dashboard_view),
        name="admin-grafana-dashboard",
    ),
    path("ops-gateway/", admin.site.urls),
    path("api-auth/", include("rest_framework.urls")),
    path("metrics", metrics_view, name="prometheus-django-metrics"),
    # path("api/", include(API_URLS)),
    re_path(r"^(?:v\d+\.\d+\.\d+/)?api/",include(API_URLS), name="api-urls"),
    path("auth/token/logout/", TokenDestroyView.as_view(), name="token_logout"),
    # Browser pages for Djoser's JSON password reset (link in the reset email).
    path(
        "password/reset/",
        PasswordResetPageView.as_view(),
        name="password-reset",
    ),
    path(
        "password/reset/confirm/<str:uid>/<str:token>/",
        PasswordResetPageView.as_view(),
        name="password-reset-confirm",
    ),
    path("auth/", include(_account_router.urls)),
    # Ahead of djoser's own login route, which it shadows: same optional
    # trailing slash, so neither form skips the "auth" rate limit.
    re_path(r"^auth/token/login/?$", TokenCreateView.as_view(), name="login"),
    path("auth/", include("djoser.urls.authtoken")),
    # Deprecated aliases for routes that now live under /api/v2.0.0/.
    path(
        "report/",
        deprecated_route(ReportJokeView.as_view(), "/api/v2.0.0/reports/"),
        name="report-joke",
    ),
    path(
        "insults/reference-ids/",
        deprecated_route(
            csrf_exempt(get_reference_ids), "/api/v2.0.0/insults/reference-ids/"
        ),
        name="insult-reference-ids",
    ),
]

handler404 = page_not_found_view

if settings.DEBUG:
    with contextlib.suppress(ImportError):
        urlpatterns.insert(3, path("__debug__/", include("debug_toolbar.urls")))
