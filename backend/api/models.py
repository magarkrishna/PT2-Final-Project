
from django.conf import settings
from django.db import models


class Session(models.Model):
    """One uploaded talk and its analysis result."""

    class Status(models.TextChoices):
        DONE = "done", "Done"
        FAILED = "failed", "Failed"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="sessions",
    )

    # Store the original uploaded recording.
    recording = models.FileField(
        upload_to="recordings/",
        blank=True,
        max_length=255,
    )

    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.FAILED,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    duration = models.FloatField(null=True, blank=True)
    overall_score = models.FloatField(null=True, blank=True)
    audio = models.JSONField(default=dict, blank=True)
    report = models.JSONField(default=dict, blank=True)
    error = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"Session #{self.pk} ({self.user}) - {self.status}"
