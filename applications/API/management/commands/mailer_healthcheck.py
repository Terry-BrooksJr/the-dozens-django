"""Health check for the django-mailer queue worker (``manage.py runmailer_pg``).

The worker has no HTTP port, so the image's default HEALTHCHECK (which curls
gunicorn) can't be used for it. Run this command as the container's
healthcheck instead; it exits 0 when healthy and 1 when not.

``runmailer_pg`` LISTENs on a Postgres channel in its main thread and sends
mail from a daemon worker thread. If that thread dies or hangs (an exception
or a stuck SMTP connection in ``send_all()``), the process keeps running and
the container looks healthy while mail piles up. So the check looks at the
effects instead of the process:

1. the database is reachable;
2. some session is LISTENing on the mailer's channel (Postgres only), so a
   dropped listener connection is caught;
3. no sendable (non-deferred) message has waited longer than ``--max-age``.
   The worker retries the queue every ``MAILER_EMPTY_QUEUE_SLEEP`` seconds, so
   a message older than a few of those intervals means it isn't sending.

Deferred messages (a send failed) are reported but don't fail the check:
django-mailer only retries them via ``manage.py retry_deferred``.
"""

from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connections
from django.utils import timezone
from mailer.models import Message
from mailer.postgres import CHANNEL

# A message may legitimately wait a few beat intervals (e.g. a slow SMTP
# server), so the default allows 5 intervals, and never less than 5 minutes.
_MIN_MAX_AGE_SECONDS = 300
_BEAT_INTERVALS = 5


def default_max_age_seconds() -> int:
    """Return how long a sendable message may wait before the check fails."""
    sleep = getattr(settings, "MAILER_EMPTY_QUEUE_SLEEP", None) or 30
    return max(_MIN_MAX_AGE_SECONDS, _BEAT_INTERVALS * int(sleep))


class Command(BaseCommand):
    """Exit 0 if the mailer worker is healthy, 1 (with the reason) if not."""

    help = (
        "Checks the django-mailer worker: database reachable, a listener on the "
        "mailer channel, and no sendable message older than --max-age seconds."
    )

    def add_arguments(self, parser):
        """Register ``--max-age`` and ``--skip-listener``."""
        parser.add_argument(
            "--max-age",
            type=int,
            default=None,
            help=(
                "Seconds a non-deferred message may wait before the check fails "
                "(default: 5 x MAILER_EMPTY_QUEUE_SLEEP, at least 300)."
            ),
        )
        parser.add_argument(
            "--skip-listener",
            action="store_true",
            help="Don't require a session LISTENing on the mailer channel.",
        )

    def handle(self, *args, **opts):
        """Run the checks and exit non-zero on the first failure."""
        max_age = opts["max_age"] or default_max_age_seconds()
        db_alias = Message.objects.db

        try:
            connections[db_alias].ensure_connection()
        except Exception as exc:  # any driver error means "can't reach the DB"
            raise CommandError(
                f"mailer unhealthy: database unreachable ({exc})"
            ) from exc

        if not opts["skip_listener"] and not self._listener_present(db_alias):
            raise CommandError(
                f"mailer unhealthy: no session is listening on '{CHANNEL}' "
                "(is runmailer_pg running?)"
            )

        oldest = (
            Message.objects.non_deferred()
            .order_by("when_added")
            .values_list("when_added", flat=True)
            .first()
        )
        queued = Message.objects.non_deferred().count()
        deferred = Message.objects.deferred().count()

        if oldest is not None:
            age = timezone.now() - oldest
            if age > timedelta(seconds=max_age):
                raise CommandError(
                    f"mailer unhealthy: {queued} queued message(s), oldest waiting "
                    f"{int(age.total_seconds())}s (limit {max_age}s)"
                )

        self.stdout.write(
            self.style.SUCCESS(
                f"mailer ok: {queued} queued, {deferred} deferred (limit {max_age}s)"
            )
        )

    @staticmethod
    def _listener_present(db_alias: str) -> bool:
        """Return whether another session is LISTENing on the mailer channel.

        Only Postgres has LISTEN/NOTIFY; on other backends there's nothing to
        check, so this returns True.
        """
        conn = connections[db_alias]
        if conn.vendor != "postgresql":
            return True
        with conn.cursor() as cursor:
            # A listener's last statement is its LISTEN, since it only waits
            # for notifications afterwards; its worker thread uses its own
            # connection. Sessions of the same role can see each other's query
            # text, and the worker and this check use the same credentials.
            cursor.execute(
                "SELECT EXISTS (SELECT 1 FROM pg_stat_activity "
                "WHERE datname = current_database() AND pid <> pg_backend_pid() "
                "AND query ILIKE %s)",
                [f"LISTEN {CHANNEL}%"],
            )
            return bool(cursor.fetchone()[0])
