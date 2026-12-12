"""
module: applications.API.models


This module defines the Insult and InsultReview models, which are used to manage insults and their reviews in the system, as well as the InsultCategory model for insult resource categorization. Each model contains methods for manipulating the associated resource.

For instance, the Insult model's methods allow for removing, approving, and re-categorizing task. The models and their methods are designed to work with Django's ORM and include various fields and methods for managing the data effectively.
"""

from __future__ import annotations

import base64
import binascii
import secrets

from django.conf import settings
from django.contrib.auth.models import User
from django.core.mail import mail_admins
from django.db import IntegrityError, models
from django.db.models import F
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django_prometheus.models import ExportModelOperationsMixin
from loguru import logger
from simple_history.models import HistoricalRecords

from common.metrics import metrics


class Base64DecoderException(Exception):
    """Custom exception for base64 decoding errors."""


class Base64EncoderException(Exception):
    """Custom exception for base64 encoding errors."""


def encode_base64(number: int) -> str:
    """
    Encodes a positive integer as a base64 string.

    This function takes a positive integer and returns its base64-encoded string representation.

    Args:
        number (int): The positive integer to encode.

    Returns:
        str: The base64-encoded string representation of the input number.

    Raises:
        Base64EncoderException: If the input number is not positive.
    """
    if number <= 0:
        raise Base64EncoderException("Number must be non-negative")
    try:
        return base64.b64encode(str(number).encode()).decode()
    except Exception as e:
        logger.exception(f"Unable to Encode Reference ID for Insult {number}: {e!s}")
        raise Base64EncoderException(str(e)) from e


class StatusTransitionMetricsMixin:
    """Remember the ``status`` a row was loaded with, for transition metrics.

    ``record_status_transition`` (a post_save receiver below) compares it with
    the saved value to count ``old -> new`` status changes. Changes made with
    ``QuerySet.update()`` bypass save() and aren't seen here.
    """

    @classmethod
    def from_db(cls, db, field_names, values):
        """Load the instance and note its status (absent if deferred)."""
        instance = super().from_db(db, field_names, values)
        instance._loaded_status = instance.__dict__.get("status")
        return instance


class PublicInsultCategoryManager(models.Manager):
    """Manager that hides internal/test categories (``IGNORED_INSULT_CATEGORIES``)."""

    def get_queryset(self):
        """Return categories excluding those listed in ``IGNORED_INSULT_CATEGORIES``."""
        return (
            super()
            .get_queryset()
            .exclude(category_key__in=settings.IGNORED_INSULT_CATEGORIES)
        )


class InsultCategory(ExportModelOperationsMixin("insult_categories"), models.Model):
    """A category of insult (e.g. "Poor"), keyed by a short code and grouped by theme."""

    category_key = models.CharField(max_length=5, unique=True, primary_key=True)
    name = models.CharField(max_length=255, unique=True)
    description = models.TextField()
    theme = models.ForeignKey(
        "Theme", on_delete=models.CASCADE, related_name="insult_categories"
    )

    def __str__(self):
        """Return the category key."""
        return f"{self.category_key}"

    def lower(self):
        """Returns the name of the category in lowercase."""
        return self.name.lower()

    @property
    def count(self) -> int:
        """
        Returns the count of active insults in this category.

        Uses the ``active_insult_count`` annotation when the queryset provides
        one, so serializing many categories doesn't issue a COUNT per row:

        Example:
            from django.db.models import Count, Q
            categories = InsultCategory.objects.annotate(
                active_insult_count=Count('insult', filter=Q(insult__status=Insult.STATUS.ACTIVE))
            )

        Without the annotation it falls back to one COUNT query.
        """
        annotated = getattr(self, "active_insult_count", None)
        if annotated is not None:
            return annotated
        return Insult.objects.filter(category=self, status=Insult.STATUS.ACTIVE).count()

    public = PublicInsultCategoryManager()
    objects = models.Manager()

    class Meta:
        db_table = "insult_categories"
        verbose_name = _("Insult Category")
        verbose_name_plural = _("Insult Categories")
        managed = True
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["category_key", "name"], name="unique_category_key_name"
            ),
        ]
        indexes = [
            models.Index(fields=["category_key"], name="idx_category_key"),
            models.Index(fields=["name"], name="idx_name"),
        ]


class Theme(models.Model):
    """A top-level grouping of related insult categories."""

    theme_key = models.CharField(max_length=5, unique=True, primary_key=True)
    theme_name = models.CharField(max_length=255, unique=True)
    description = models.TextField()

    def __str__(self):
        """Return the theme name followed by its key."""
        return f"{self.theme_name}({self.theme_key})"

    def lower(self):
        """Returns the name of the theme in lowercase."""
        return self.theme_name.lower()

    class Meta:
        db_table = "themes"
        verbose_name = _("Theme")
        verbose_name_plural = _("Themes")
        managed = True
        ordering = ["theme_name"]
        constraints = [
            models.UniqueConstraint(
                fields=["theme_key", "theme_name"], name="unique_theme_key_name"
            ),
        ]
        indexes = [
            models.Index(fields=["theme_key"], name="idx_theme_key"),
            models.Index(fields=["theme_name"], name="idx_theme_name"),
        ]


class PublicInsultManager(models.Manager):
    """Manager that returns only active insults outside ignored categories."""

    def get_queryset(self):
        """Return active insults excluding ``IGNORED_INSULT_CATEGORIES``."""
        return (
            super()
            .get_queryset()
            .filter(status=Insult.STATUS.ACTIVE)
            .exclude(category__category_key__in=settings.IGNORED_INSULT_CATEGORIES)
        )


class Insult(
    ExportModelOperationsMixin("insult"), StatusTransitionMetricsMixin, models.Model
):
    """
    Model representing an Insult with various attributes and methods for manipulation. This model represents an Insult with fields like content, category, nsfw, added_on, added_by, last_modified, and status. It includes methods for removing, approving, marking for review, re-categorizing, and reclassifying insults.

    Methods:
        - remove_insult(): Removes insult visibility from the API (Soft Delete).
        - approve_insult(): Adds a Pending insult to the API.
        - mark_insult_for_review(): Removes insult visibility from the API.
        - re_categorize(new_category): Re-categorizes the object with a new category.
        - reclassify(nsfw_status): Changes the category of the insult.
    """

    class STATUS(models.TextChoices):
        """
        Enumeration of possible statuses for an Insult instance. This class defines the available status choices for insults, such as active, removed, pending, and rejected. These statuses are used to manage the visibility and workflow state of each insult in the system.

        Statuses:
            ACTIVE: The insult is currently active and visible.
            REMOVED: The insult has been removed from visibility (soft delete).
            PENDING: The insult is newly created awaiting review or approval.(Default for new insults)
            REJECTED: The insult has been rejected during review.
            FLAGGED: The insult has a pending review an is undiscoverable via the API
        """

        ACTIVE = "A", _("Active")
        REMOVED = "X", _("Inactive/Removed")
        PENDING = "P", _("Pending - New")
        REJECTED = "R", _("Rejected")
        FLAGGED = "F", _("Flagged for Review")

    content = models.TextField(
        null=False,
        blank=False,
        error_messages={"required": "Insults must have content"},
    )
    insult_id = models.AutoField(primary_key=True)
    is_admin_modified = models.BooleanField(default=False, null=True, blank=True)
    modified_content = models.TextField(null=True, blank=True)
    reviewer_notes = models.TextField(null=True, blank=True)
    history = HistoricalRecords()
    reference_id = models.CharField(
        max_length=50,
        unique=True,
        editable=False,
        db_index=True,
        blank=True,
        null=True,
        verbose_name="Reference ID",
        db_comment="Unique reference ID for the insult, generated from the primary key.",
        help_text="Unique identifier for the insult, generated from the primary key.",
    )
    theme = models.ForeignKey(Theme, on_delete=models.PROTECT)
    category = models.ForeignKey(InsultCategory, on_delete=models.PROTECT)
    nsfw = models.BooleanField()
    added_on = models.DateTimeField(null=False, blank=False, auto_now_add=True)
    reports_count = models.PositiveIntegerField(default=0, null=True)
    added_by = models.ForeignKey(User, on_delete=models.PROTECT)
    last_modified = models.DateTimeField(auto_now=True, blank=True, null=True)
    status = models.CharField(
        null=False,
        blank=False,
        max_length=2,
        default=STATUS.PENDING,
        choices=STATUS.choices,
        db_index=True,
    )

    def set_reference_id(self):
        """
        Generates and assigns a unique reference ID for the insult if it does not already have one.

        This method creates a unique reference ID using a random prefix and a base64-encoded insult_id pk.
        Since the insult_id is unique, the reference ID will be unique by design.

        After stamping the ID, notifies admins by email when the insult is in
        PENDING status so they can review it promptly.

        Returns:
            str: The generated reference ID
        """
        # Only generate reference_id if it is not set and insult_id exists
        if self.insult_id and not self.reference_id:
            # Generate reference_id - unique by design since based on unique PK
            prefix = secrets.choice(settings.INSULT_REFERENCE_ID_PREFIX_OPTIONS)
            self.reference_id = f"{prefix}_{encode_base64(int(self.insult_id))}"
            # Only update the reference_id field
            self.save(update_fields=["reference_id"])
            if self.status == Insult.STATUS.PENDING:
                self._notify_admins_pending()
            return self.reference_id

    def _notify_admins_pending(self):
        """
        Emails settings.ADMINS that this new insult requires approval.

        Called exclusively from set_reference_id() so self.reference_id is
        always populated before the email is composed.

        Logs:
            Info:  Confirmation that the notification was dispatched.
            Error: Any exception raised during send, without re-raising so that
                   a mail failure never breaks the insult-creation flow.
        """
        try:
            submitter = self.added_by
            submitter_name = submitter.get_full_name() or submitter.username

            subject = f"New Insult Pending Approval [{self.reference_id}]"
            message = (
                f"A new insult has been submitted and is awaiting your approval.\n\n"
                f"Details\n"
                f"-------\n"
                f"Reference ID : {self.reference_id}\n"
                f"Submitted By : {submitter_name} (@{submitter.username})\n"
                f"Category     : {self.category}\n"
                f"NSFW         : {'Yes' if self.nsfw else 'No'}\n"
                f"Submitted On : {self.added_on}\n\n"
                f"Content\n"
                f"-------\n"
                f"{self.content}\n\n"
                f"Admin Review\n"
                f"------------\n"
                f"https://api.yo-momma.io{reverse('admin:API_insult_change', args=[self.insult_id])}\n"
            )

            mail_admins(subject, message, fail_silently=False)
            logger.info(
                f"Admin notification sent for pending insult {self.reference_id}"
            )
        except Exception as e:
            logger.error(
                f"Failed to send admin notification for pending insult "
                f"{self.reference_id!r}: {e}"
            )

    def _notify_owner_joke_status_change(self, outcome: str):
        """
        Emails the submitter the outcome of a moderator review.

        Called from the admin review buttons (InsultAdmin._report_review_result)
        after the review has been saved, so every field already holds its
        post-review value (new category, NSFW rating, modified text, etc.).

        Args:
            outcome: The review result; one of
                applications.API.emails.REVIEW_OUTCOMES' keys: "approved",
                "modified", "rejected" (new submissions) or "reclassified",
                "recategorized", "removed", "kept" (flagged insults).

        Logs:
            Info:  Confirmation that the notification was dispatched.
            Error: Any exception raised during send, without re-raising so that
                   a mail failure never breaks the review flow.
        """
        # Imported here: emails.py is a leaf module, but keeping models free of
        # module-level email imports avoids future import cycles.
        from .emails import SubmissionReviewEmail

        try:
            submitter = self.added_by
            if not submitter.email:
                logger.warning(
                    f"Unable to notify owner for {self.reference_id}: no email address"
                )
                return

            is_modified = outcome == "modified"
            if is_modified and not self.reviewer_notes:
                logger.warning(
                    f"Not notifying owner for {self.reference_id}: "
                    f"modified insults require reviewer notes"
                )
                return

            site_url = "https://api.yo-momma.io"
            context = {
                "submitter_name": submitter.first_name or submitter.username,
                # Keep the original as the before-value for a modification;
                # later flagged reviews should quote the published edit.
                "joke_content": (
                    self.content
                    if is_modified or not self.is_admin_modified
                    else self.modified_content
                ),
                # Only a "modified" review's edit and notes belong in this email;
                # an older modification's notes must not leak into later reviews.
                "modified_content": (
                    (self.modified_content or "") if is_modified else ""
                ),
                "reviewer_notes": (self.reviewer_notes or "") if is_modified else "",
                "reference_id": self.reference_id,
                "category_name": self.category.name,
                "nsfw": self.nsfw,
                "reviewed_on": self.last_modified,
                "joke_url": f"{site_url}/api/insults/{self.reference_id}/",
                "submit_url": f"{site_url}/api/swagger/",
                "site_url": site_url,
                "site_domain": "api.yo-momma.io",
            }

            sent = SubmissionReviewEmail(
                outcome=outcome, context=context, to=[submitter.email]
            ).send()
            if not sent:
                logger.error(
                    f"Failed to send owner notification for insult "
                    f"{self.reference_id!r}: no message was queued"
                )
                return
            logger.success(
                f"Insult owner {submitter.username} notified of {outcome} "
                f"outcome for {self.reference_id}"
            )
        except Exception as e:
            logger.error(
                f"Failed to send owner notification for insult "
                f"{self.reference_id!r}: {e}"
            )

    def __str__(self) -> str:
        """Return the reference ID, category, and NSFW flag."""
        return f"{self.reference_id} - ({self.category}) - NSFW: {self.nsfw}"

    def clean(self):
        """
        Validates that the insult's theme matches its category's theme.

        This method is called during form validation and when full_clean() is called.
        It ensures data consistency by enforcing that an insult's theme must always
        match the theme of its category.

        Raises:
            ValidationError: If theme doesn't match category's theme.
        """
        super().clean()
        if self.category and self.theme and self.category.theme_id != self.theme.pk:
            from django.core.exceptions import ValidationError

            raise ValidationError(
                {
                    "theme": f"Insult theme must match category theme. "
                    f'Category "{self.category.name}" belongs to theme "{self.category.theme.theme_name}", '
                    f'but insult is assigned to theme "{self.theme.theme_name}".'
                }
            )

    def save(self, *args, **kwargs):
        """
        Override save to automatically set theme from category.

        This ensures that the insult's theme always matches its category's theme,
        preventing data inconsistency. If a category is set, the theme will be
        automatically derived from it.

        Args:
            *args: Variable length argument list.
            **kwargs: Arbitrary keyword arguments.
        """
        # Automatically set theme from category to ensure consistency
        if self.category_id and not self.theme_id:
            self.theme = self.category.theme
        elif (
            # If both are set, ensure they match
            self.category_id
            and self.theme_id
            and self.category.theme_id != self.theme_id
        ):
            logger.warning(
                f"Insult theme mismatch detected for {self.reference_id or 'new insult'}. "
                f"Automatically updating theme to match category's theme."
            )
            self.theme = self.category.theme

        super().save(*args, **kwargs)

    @property
    def open_report_count(self) -> int:
        """Returns the count of open reports for this insult."""
        return self.reports.filter(status=InsultReview.STATUS.PENDING).count()

    @classmethod
    def get_by_reference_id(
        cls: type[Insult], reference_id: str, active_only: bool = True
    ) -> Insult | None:
        """
        Retrieves an Insult instance by its reference ID.

        This class method decodes the provided reference ID, extracts the primary key, and fetches the corresponding Insult object from the database. If the reference ID is invalid or the object does not exist, it returns None.

        Args:
            reference_id (str): The unique reference ID of the insult.
            active_only (bool): Restrict the lookup to ACTIVE insults. Internal
                callers that must resolve non-public insults (e.g. linking a
                review to an already-flagged insult) pass False.

        Returns:
            Optional[Insult]: The Insult instance if found, otherwise None.
        """
        for prefix in settings.INSULT_REFERENCE_ID_PREFIX_OPTIONS:
            if reference_id.startswith(prefix):
                # Extract base64 part and decode to PK
                if reference_id.startswith(f"{prefix}_"):
                    base64_part = reference_id[len(prefix) + 1 :]
                else:
                    base64_part = reference_id[len(prefix) :]
                try:
                    decoded_bytes = base64.b64decode(base64_part)
                    pk_str = decoded_bytes.decode("utf-8")
                    pk = int(pk_str)
                except (binascii.Error, ValueError) as e:
                    logger.warning(f"Invalid base64 part: {base64_part} ({e})")
                    return None
                try:
                    # Detail lookups must enforce the same visibility boundary as
                    # the public manager; otherwise a reference ID exposes
                    # rejected, pending, flagged, or removed submissions.
                    filters = {"pk": pk}
                    if active_only:
                        filters["status"] = cls.STATUS.ACTIVE
                    return cls.objects.get(**filters)
                except cls.DoesNotExist:
                    logger.warning(f"Insult with PK {pk} does not exist.")
                    return None

    def remove_insult(self):
        """Removes insult visibility from the API. (Soft Delete)
        Logs:
            Success: Logs the PK of the modified Insult Instance
            Exception: If the Insult unable top be removed.
        Returns:
            None
        """

        try:
            self.status = Insult.STATUS.REMOVED  # Set status to REMOVED
            self.last_modified = timezone.now()
            self.save(update_fields=["status", "last_modified"])
            logger.success(f"Successfully Removed {self.reference_id}")
        except Exception as e:
            logger.error(f"Unable to Remove Insult ({self.reference_id}): {e}")

    def approve_insult(self):
        """Adds a Pending insult to the API.

        Updates the Insult.status of the current object to approved, making the current instance discoverable by the API Serializers and Filters.
        Logs:
            Success: Logs the PK of the modified Insult Instance
            Exception: If the Insult is unable to be removed.

        Returns:
            None
        """

        try:
            self.status = Insult.STATUS.ACTIVE  # Set status to ACTIVE
            self.last_modified = timezone.now()
            self.save(update_fields=["status", "last_modified"])
            logger.success(f"Successfully Approved {self.reference_id}")
        except Exception as e:
            logger.error(f"Unable to Approve Insult({self.reference_id}): {e}")

    def reject_insult(self):
        """Rejects a Pending insult so it never becomes discoverable by the API.

        Logs:
            Success: Logs the reference ID of the rejected Insult Instance
            Exception: If the Insult is unable to be rejected.

        Returns:
            None
        """

        try:
            self.status = Insult.STATUS.REJECTED  # Set status to REJECTED
            self.last_modified = timezone.now()
            self.save(update_fields=["status", "last_modified"])
            logger.success(f"Successfully Rejected {self.reference_id}")
        except Exception as e:
            logger.error(f"Unable to Reject Insult({self.reference_id}): {e}")

    def approve_with_modifications(self, modified_content: str, reviewer_notes: str):
        """Approves a Pending insult after a moderator edit.

        The submitter's original ``content`` is kept as-is; the edited text and
        the moderator's reasoning are stored in ``modified_content`` and
        ``reviewer_notes``, and ``is_admin_modified`` is set.

        Args:
            modified_content: The edited joke text as published.
            reviewer_notes: The moderator's explanation of the change.

        Logs:
            Success: Logs the reference ID of the modified Insult Instance
            Exception: If the Insult is unable to be approved with modifications.

        Returns:
            None
        """

        try:
            self.status = Insult.STATUS.ACTIVE  # Set status to ACTIVE
            self.is_admin_modified = True
            self.modified_content = modified_content
            self.reviewer_notes = reviewer_notes
            self.last_modified = timezone.now()
            self.save(
                update_fields=[
                    "status",
                    "is_admin_modified",
                    "modified_content",
                    "reviewer_notes",
                    "last_modified",
                ]
            )
            logger.success(f"Successfully Approved (Modified) {self.reference_id}")
        except Exception as e:
            logger.error(
                f"Unable to Approve Insult with Modifications({self.reference_id}): {e}"
            )

    def mark_insult_for_review(self):
        """Removes insult visibility from the API.

        Logs:
            Exception: If the Insult is unable to be reviewed.

        Returns:
            None
        """

        try:
            self.status = Insult.STATUS.PENDING  # Set status to PENDING
            self.last_modified = timezone.now()
            self.save(update_fields=["status", "last_modified"])
            logger.warning(f"Successfully Sent to Review {self.reference_id}")
        except Exception as e:
            logger.error(f"Unable to Send For Review({self.reference_id}): {e}")

    def re_categorize(self, new_category):
        """Re-categorizes the object with a new category.

        Also automatically updates the theme to match the new category's theme,
        ensuring data consistency.

        Args:
            new_category (InsultCategory): The new category to assign to the Insult.

        Logs:
            Exception: If an error occurs while re-categorizing the object.

        Returns:
            None
        """
        try:
            self.category = new_category
            # Automatically update theme to match new category's theme
            self.theme = new_category.theme
            self.last_modified = timezone.now()
            self.save(update_fields=["category", "theme", "last_modified"])
            logger.success(
                f"Successfully Re-Categorized {self.reference_id} to {self.category} "
                f"(theme: {self.theme.theme_name})"
            )
        except Exception as e:
            logger.error(
                f"Unable to Re-Categorize {self.reference_id} to {new_category}: {e}"
            )

    def reclassify(self, nsfw_status):
        """Changes the category of the insult

        Logs:
            Exception: If the Insult is unable to be removed.

        Returns:
            None
        """
        try:
            self.nsfw = nsfw_status
            self.last_modified = timezone.now()
            self.save(update_fields=["nsfw", "last_modified"])
            logger.success(
                f"Successfully reclassified {self.reference_id} to {self.nsfw}"
            )
        except Exception as e:
            logger.error(f"Unable to ReClassify Insult {self.reference_id}: {e}")

    # NOTE: Add the PublicInsultManager to the Insult model
    public = PublicInsultManager()
    objects = models.Manager()

    class Meta:
        db_table = "insults"
        ordering = ["nsfw", "category"]
        verbose_name = "Insult/Joke"
        verbose_name_plural = "Insults/Jokes"
        managed = True
        indexes = [
            models.Index(fields=["category"], name="idx_category"),
            models.Index(fields=["category", "nsfw"], name="idx_nsfw_category"),
            models.Index(fields=["nsfw"], name="idx_nsfw"),
            models.Index(fields=["added_by"], name="idx_added_by"),
            models.Index(fields=["reference_id"], name="idx_reference_id"),
            models.Index(
                fields=["reference_id", "insult_id"], name="idx_reference_id_pk"
            ),
            models.Index(
                fields=["added_by", "status", "category"],
                name="idx_added_status_cat",
            ),
        ]


class InsultReview(
    ExportModelOperationsMixin("jokeReview"), StatusTransitionMetricsMixin, models.Model
):
    """
    Model representing an Insult Review with methods for marking different review types.

    This model represents an Insult Review with fields like insult_id, anonymous, reporter_first_name, post_review_contact_desired, reporter_email, date_submitted, date_reviewed, rationale_for_review, review_type, and status. It includes methods for marking the review as reclassified, re-categorized, not reclassified, removed, and reclassified.

    Methods:
        - mark_review_not_reclassified(): Marks the review as Not reclassified.
        - mark_review_recatagoized(): Marks the review as re-categorized.
        - mark_review_not_recatagoized(): Marks the review as reclassified.
        - mark_review_removed(): Marks the review as removed.
        - mark_review_reclassified(): Marks the review as reclassified.
    """

    class REVIEW_TYPE(models.TextChoices):
        """
        Enumeration of possible review types for an InsultReview.

        This class defines the high-level intent behind a submitted review, such as reclassification, recategorization, or different removal reasons.

        Types:
            RECLASSIFY: Request to change the NSFW/classification of the joke.
            RECATEGORIZE: Request to move the joke to a different category.
            REMOVAL: Request to remove the joke due to quality concerns.
            DUPLICATE: Request to remove the joke because it duplicates an existing one.
            MALICIOUS: Request to remove the joke because it is harmful or malicious.
        """

        RECLASSIFY = "RE", _("Joke Reclassification")
        RECATEGORIZE = "RC", _("Joke Recategorization")
        REMOVAL = "RX-Q", _("Joke Removal - Quality Issue")
        DUPLICATE = "RX-D", _("Joke Removal - Duplicate")
        MALICIOUS = "RX-M", _("Joke Removal - Malicious")

    class STATUS(models.TextChoices):
        """
        Enumeration of possible processing outcomes for an InsultReview.

        This class captures the review lifecycle, indicating whether a joke remains unchanged, is reclassified, recategorized, or removed after review.

        Statuses:
            PENDING: The review has been submitted but not yet processed.
            NEW_CLASSIFICATION: The review resulted in a new explicit NSFW classification setting.
            SAME_CLASSIFICATION: The review resulted in no change to the existing NSFW classification.
            NEW_CATEGORY: The review resulted in assignment to a new joke category.
            SAME_CATEGORY: The review resulted in no change to the existing joke category.
            REMOVED: The review resulted in the joke being removed from circulation.
        """

        PENDING = "P", _("Pending")
        NEW_CLASSIFICATION = "NCE", _("Completed - New Explicitly Setting")
        SAME_CLASSIFICATION = "SCE", _("Completed - No New Explicitly Setting")
        NEW_CATEGORY = "NJC", _("Completed - Assigned to New Category")
        SAME_CATEGORY = "SJC", _("Completed - No New Category Assigned")
        REMOVED = "X", _("Completed - Joke Removed")

    insult_reference_id = models.CharField(max_length=50)
    anonymous = models.BooleanField(default=False)
    insult = models.ForeignKey(
        Insult, on_delete=models.CASCADE, related_name="reports", blank=True, null=True
    )
    reporter_first_name = models.CharField(max_length=80, null=True, blank=True)
    reporter_last_name = models.CharField(max_length=80, null=True, blank=True)
    post_review_contact_desired = models.BooleanField(default=False)
    history = HistoricalRecords()
    reporter_email = models.EmailField(null=True, blank=True)
    # Set once, on creation (auto_now would reset it on every save, including
    # when the review is decided).
    date_submitted = models.DateTimeField(auto_now_add=True)
    date_reviewed = models.DateTimeField(null=True, blank=True)
    rationale_for_review = models.TextField()
    reviewer = models.ForeignKey(
        User, on_delete=models.DO_NOTHING, null=True, blank=True
    )
    review_type = models.CharField(
        max_length=4, choices=REVIEW_TYPE.choices, null=False, blank=False
    )
    status = models.CharField(
        max_length=3,  # Add max_length based on your choices
        choices=STATUS.choices,
        default=STATUS.PENDING,
        null=False,  # Remove null since we have a default
        blank=False,
    )

    def __str__(self):
        """Return the reference ID, review type, submission date, and status."""
        return f"Joke: {self.insult_reference_id} - Review Type: {self.review_type} - Submitted: {self.date_submitted}({self.status})"

    def set_insult(self) -> None:
        """Get the associated Insult instance."""
        try:
            # Decode the reference ID to get the insult ID
            if not self.insult_reference_id:
                raise IntegrityError(
                    "Insult Reference ID must be provided to set the related Insult."
                )
            if not self.insult and (
                found_insult := Insult.get_by_reference_id(
                    self.insult_reference_id, active_only=False
                )
            ):
                logger.info(
                    f"Setting Insult for Review {self.insult_reference_id} - {found_insult.insult_id}"
                )
                self.insult = found_insult
                self.save(update_fields=["insult"])
        except Insult.DoesNotExist as e:
            logger.error(
                f"Insult with reference ID {self.insult_reference_id} does not exist."
            )
            raise IntegrityError(
                f"Reviews Must Be Associated with a VALID Insult. Insult with reference ID {self.insult_reference_id} does not exist."
            ) from e
        except Base64DecoderException as base64_error:
            logger.error(
                f"Base64 decoding error for reference ID {self.insult_reference_id}: {base64_error}"
            )
            raise IntegrityError(
                f"Reviews Must include a valid insult reference id that conforms to a pre-fixed Base64 format. Either value after the prefix is invalid  for Insult Reference ID: {self.insult_reference_id}"
            ) from base64_error
        except Exception as e:
            logger.error(f"Generalized Insult Setting Error: {e!s}")
            raise IntegrityError(f"Generalized Insult Setting Error: {e!s}") from e

    def mark_review_not_reclassified(self, reviewer: User):
        """Marks the review as Not reclassified.

        This method sets the status of the review to "SCE" (Same Classification - nsfw) and updates the date_reviewed field to the current date and time. It also logs a success message indicating that the review has been marked as reclassified.

        Args:
            reviewer(User) User Type Representation of the API Administrator making the determination of the review.

        Logs:
            Exception: If there is an error updating the review.
        """

        try:
            self.status = self.STATUS.SAME_CLASSIFICATION
            self.reviewer = reviewer
            self.date_reviewed = timezone.localdate()
            logger.success(f"Marked {self.insult_reference_id} as Not Reclassified")
            self.save(update_fields=["status", "reviewer", "date_reviewed"])
        except Exception as e:
            logger.error(f"ERROR: Unable to Update {self.insult_reference_id}: {e!s}")

    def mark_review_recategorized(self, reviewer: User):
        """Mark the review as resolved by moving the insult to a new category.

        Args:
            reviewer(User): The administrator resolving the review.
        """
        try:
            self.status = self.STATUS.NEW_CATEGORY
            self.reviewer = reviewer
            self.date_reviewed = timezone.localdate()
            logger.success(f"Marked {self.insult_reference_id} as Recategorized")
            self.save(update_fields=["status", "reviewer", "date_reviewed"])
        except Exception as e:
            logger.error(f"ERROR: Unable to Update {self.insult_reference_id}: {e!s}")

    def mark_review_not_recatagoized(self, reviewer: User | None = None):
        """Marks the review as not requiring recategorization.

        This method sets the status of the review to "SJC" (Same Joke Category) and updates the date_reviewed field to the current date and time. It also logs a success message indicating that the review has been marked as not recategorized.

        Args:
            reviewer (User, optional): User Type Representation of the API Administrator making the determination of the review.

        Logs:
            Exception: If there is an error updating the review.
        """

        try:
            self.status = self.STATUS.SAME_CATEGORY
            if reviewer:
                self.reviewer = reviewer
            self.date_reviewed = timezone.localdate()
            self.save(update_fields=["status", "reviewer", "date_reviewed"])
            logger.success(f"Marked {self.insult_reference_id} as Not Recategorized")
        except Exception as e:
            logger.error(f"ERROR: Unable to Update {self.insult_reference_id}: {e!s}")

    def mark_review_removed(self, reviewer: User | None = None):
        """Marks the review as removed.

        This method sets the status of the review to "REMOVED" and updates the date_reviewed field to the current date and time. It also logs a success message indicating that the review has been marked as removed.

        Args:
            reviewer (User, optional): User Type Representation of the API Administrator making the determination of the review.

        Logs:
            Exception: If there is an error updating the review.
        """

        try:
            self.status = self.STATUS.REMOVED
            if reviewer:
                self.reviewer = reviewer
            self.date_reviewed = timezone.localdate()
            self.save(update_fields=["status", "reviewer", "date_reviewed"])
            logger.success(f"Marked {self.insult_reference_id} as Removed")
        except Exception as e:
            logger.error(f"ERROR: Unable to Update {self.insult_reference_id}: {e!s}")

    def mark_review_not_removed(self, reviewer: User | None = None):
        """Close a removal request without removing the joke.

        InsultReview has no dedicated "not removed" status, so the report closes
        as "same category" (no change made), matching how the admin resolves
        other declined reports.

        Args:
            reviewer (User, optional): The administrator resolving the review.

        Logs:
            Exception: If there is an error updating the review.
        """

        try:
            self.status = self.STATUS.SAME_CATEGORY
            if reviewer:
                self.reviewer = reviewer
            self.date_reviewed = timezone.localdate()
            self.save(update_fields=["status", "reviewer", "date_reviewed"])
            logger.success(f"Marked {self.insult_reference_id} as Not Removed")
        except Exception as e:
            logger.error(f"ERROR: Unable to Update {self.insult_reference_id}: {e!s}")

    def mark_review_reclassified(self, reviewer: User):
        """Marks the review as reclassified.

            This method sets the status of the review to "NCE" (New Classification - nsfw) and updates the date_reviewed field to the current date and time. It also logs a success message indicating that the review has been marked as reclassified.
        `   Args:
                reviewer(User) User Type Representation of the API Administrator making the determination of the review.

            Logs:
                Exception: If there is an error updating the review.
        """

        try:
            self.status = self.STATUS.NEW_CLASSIFICATION
            self.reviewer = reviewer
            self.date_reviewed = timezone.localdate()
            logger.success(f"Marked {self.insult_reference_id} as Reclassified")
            self.save(update_fields=["status", "reviewer", "date_reviewed"])
        except Exception as e:
            logger.error(f"ERROR: Unable to Update {self.insult_reference_id}: {e!s}")

    class Meta:
        db_table = "reported_jokes"
        ordering = ["status", "-date_submitted"]
        verbose_name = "Joke Needing Review"
        verbose_name_plural = "Jokes Needing Review"
        get_latest_by = ["-date_submitted"]

        indexes = [
            models.Index(fields=["review_type"], name="idx_review_type"),
            models.Index(fields=["status"], name="idx_status"),
            models.Index(fields=["date_submitted"], name="idx_date_submitted"),
            models.Index(fields=["date_reviewed"], name="idx_date_reviewed"),
            models.Index(fields=["reviewer"], name="idx_reviewer"),
            models.Index(
                fields=["insult_reference_id"], name="idx_insult_reference_id"
            ),
            models.Index(
                fields=["insult", "insult_reference_id"], name="idx_insult_ref_id"
            ),
            # Composite indexes for common queries
            models.Index(
                fields=["status", "-date_submitted"], name="idx_status_date_sub"
            ),
        ]


# SECTION - Model Signals


@receiver(post_save, sender=Insult)
def generate_reference_id(instance, created, **kwargs):
    """Assign a reference ID to a newly created Insult.

    Args:
        instance: The Insult instance that was saved.
        created: Whether a new record was created.
        **kwargs: Additional signal arguments (unused).
    """
    if created:
        ref_id = instance.set_reference_id()
        logger.info(
            f"Successfully Created and Set Reference ID for {instance.insult_id} -> {ref_id}"
        )


@receiver(post_save, sender=InsultReview)
def flag_insult(instance, created, **kwargs):
    """
    Flags the insult as needing review when a new InsultReview is created.

    This signal handler updates the status field of the related Insult instance
    whenever a new InsultReview is saved. It ensures the related Insult is flagged for review and is not visible in the API.

    Args:
        instance: The instance of InsultReview being saved.
        created: Boolean indicating if a new record was created.
        **kwargs: Additional keyword arguments (includes `sender`, unused here
            since the `@receiver(..., sender=InsultReview)` filter already
            guarantees this only fires for InsultReview).

    Returns:
        None
    """
    if created:
        # Connect InsultReview to Insult
        if not instance.insult:
            instance.set_insult()  # Ensure the related Insult is set

        # Use atomic update with F() expression for performance
        if instance.insult_id:
            Insult.objects.filter(pk=instance.insult_id).update(
                status=Insult.STATUS.FLAGGED, reports_count=F("reports_count") + 1
            )
        metrics.record_insult_report(
            _choice_label(InsultReview.REVIEW_TYPE, instance.review_type)
        )


def _choice_label(choices, value) -> str:
    """Metric label for a TextChoices value: its member name, lowercased."""
    try:
        return choices(value).name.lower()
    except ValueError:
        return "unknown"


_STATUS_METRIC_MODELS = {"Insult": "insult", "InsultReview": "insult_review"}


@receiver(post_save, sender=Insult)
@receiver(post_save, sender=InsultReview)
def record_status_transition(sender, instance, created, raw=False, **kwargs):
    """Count insult/review status changes (``new -> status`` on creation)."""
    if raw:  # loaddata: not a real workflow event
        return
    new_status = instance.__dict__.get("status")
    if new_status is None:
        return
    old_status = None if created else getattr(instance, "_loaded_status", None)
    if created or (old_status is not None and old_status != new_status):
        metrics.record_status_transition(
            model=_STATUS_METRIC_MODELS[sender.__name__],
            from_status=(
                "new" if created else _choice_label(sender.STATUS, old_status)
            ),
            to_status=_choice_label(sender.STATUS, new_status),
        )
    instance._loaded_status = new_status


@receiver(post_delete, sender=InsultReview)
def decrement_report_count(instance, **kwargs):
    """
    Decrements the report count for an insult when an InsultReview is deleted.

    This signal handler updates the reports_count field of the related Insult instance
    whenever an InsultReview is deleted. It ensures the report count reflects the
    current number of reviews associated with the insult.
    """
    if instance.insult_id:
        # Use atomic update with F() expression for performance
        Insult.objects.filter(pk=instance.insult_id).update(
            reports_count=F("reports_count") - 1
        )
