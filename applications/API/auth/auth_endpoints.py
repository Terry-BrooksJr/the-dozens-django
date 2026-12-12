"""Authentication API Endpoints

Provides authentication endpoints with enhanced documentation.

Extends Djoser authentication views with proper OpenAPI schemas
and documentation for token-based authentication.
"""

from djoser.views import TokenCreateView as DjoserTokenCreateView
from djoser.views import TokenDestroyView as DjoserTokenDestroyView
from djoser.views import UserViewSet
from drf_spectacular.utils import OpenApiResponse, extend_schema, extend_schema_view


class AccountViewSet(UserViewSet):
    """Djoser's ``UserViewSet`` without the actions this API doesn't offer.

    A router skips an action whose attribute is ``None``, so these routes
    aren't registered at all and drop out of the OpenAPI schema with them.
    Activation emails are off (accounts are active on signup), usernames
    can't be changed, and users aren't listable.
    """

    list = None
    activation = None
    resend_activation = None
    set_username = None
    reset_username = None
    reset_username_confirm = None

    # Sign-up and password reset send email; set_password checks the current
    # password. They share the tight "auth" rate with login.
    AUTH_SCOPED_ACTIONS = frozenset(
        {"create", "set_password", "reset_password", "reset_password_confirm"}
    )

    def get_throttles(self):
        # ScopedRateThrottle reads throttle_scope per request; other actions
        # (e.g. GET /auth/users/me/) get only the general limits.
        self.throttle_scope = (
            "auth" if self.action in self.AUTH_SCOPED_ACTIONS else None
        )
        return super().get_throttles()


class TokenCreateView(DjoserTokenCreateView):
    """Djoser's login, with the tight "auth" rate against password guessing."""

    throttle_scope = "auth"


@extend_schema_view(
    post=extend_schema(
        tags=["Authentication"],
        operation_id="auth_token_destroy",
        summary="Log out (delete my token)",
        description=(
            "Delete the caller's API token, logging them out everywhere it was "
            "used. Log in again for a new one."
        ),
        responses={
            204: OpenApiResponse(
                description="Token successfully deleted and user logged out"
            )
        },
        auth=[{"TokenAuth": []}],
    )
)
class TokenDestroyView(DjoserTokenDestroyView):
    """API endpoint for user logout via token destruction.

    Provides secure logout functionality by destroying the user's
    authentication token.
    """
