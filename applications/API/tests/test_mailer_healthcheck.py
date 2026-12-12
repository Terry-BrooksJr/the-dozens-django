"""Tests for ``manage.py mailer_healthcheck``."""

from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection, connections
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from mailer.models import PRIORITY_DEFERRED, PRIORITY_MEDIUM, Message, make_message
from mailer.postgres import CHANNEL

from applications.API.management.commands.mailer_healthcheck import (
    Command,
    default_max_age_seconds,
)


def _queue_message(age_seconds: int = 0, deferred: bool = False) -> Message:
    """Save a queued message that was added ``age_seconds`` ago."""
    msg = make_message(
        subject="hi", body="body", from_email="api@example.com", to=["u@example.com"]
    )
    msg.priority = PRIORITY_DEFERRED if deferred else PRIORITY_MEDIUM
    msg.save()
    Message.objects.filter(pk=msg.pk).update(
        when_added=timezone.now() - timedelta(seconds=age_seconds)
    )
    return msg


def _run(*args) -> str:
    out = StringIO()
    call_command("mailer_healthcheck", *args, stdout=out)
    return out.getvalue()


@patch.object(Command, "_listener_present", return_value=True)
class MailerHealthcheckQueueTests(TestCase):
    """Queue checks, with the listener check stubbed out."""

    def test_empty_queue_is_healthy(self, _listener):
        self.assertIn("mailer ok: 0 queued, 0 deferred", _run())

    def test_fresh_message_is_healthy(self, _listener):
        _queue_message(age_seconds=5)
        self.assertIn("mailer ok: 1 queued", _run())

    def test_stale_message_is_unhealthy(self, _listener):
        _queue_message(age_seconds=600)
        with self.assertRaisesMessage(CommandError, "oldest waiting"):
            _run("--max-age", "300")

    def test_stale_deferred_message_is_reported_not_failed(self, _listener):
        _queue_message(age_seconds=86400, deferred=True)
        self.assertIn("0 queued, 1 deferred", _run("--max-age", "300"))

    def test_unreachable_database_is_unhealthy(self, _listener):
        with (
            patch.object(
                connections["default"],
                "ensure_connection",
                side_effect=OSError("refused"),
            ),
            self.assertRaisesMessage(CommandError, "database unreachable"),
        ):
            _run()

    @override_settings(MAILER_EMPTY_QUEUE_SLEEP=120)
    def test_default_max_age_scales_with_beat_interval(self, _listener):
        self.assertEqual(default_max_age_seconds(), 600)

    @override_settings(MAILER_EMPTY_QUEUE_SLEEP=5)
    def test_default_max_age_has_a_floor(self, _listener):
        self.assertEqual(default_max_age_seconds(), 300)


class MailerHealthcheckListenerTests(TransactionTestCase):
    """The listener check against real Postgres sessions."""

    def test_no_listener_is_unhealthy(self):
        with self.assertRaisesMessage(CommandError, f"listening on '{CHANNEL}'"):
            _run()

    def test_skip_listener(self):
        self.assertIn("mailer ok", _run("--skip-listener"))

    def test_listener_session_is_detected(self):
        listener = connection.get_new_connection(connection.get_connection_params())
        try:
            listener.autocommit = True
            listener.execute(f"LISTEN {CHANNEL};")
            self.assertIn("mailer ok", _run())
        finally:
            listener.close()
