
"""Shape helpers for the JSON returned by the API.

The contract fixes the exact keys, so the shapes are built explicitly rather
than relying on model serializers.
"""
from datetime import timezone as dt_timezone

from django.utils import timezone


def iso_datetime(value):
    """Render a datetime as an ISO-8601 UTC timestamp (e.g. ...Z)."""
    if value is None:
        return None
    if timezone.is_naive(value):
        value = timezone.make_aware(value, dt_timezone.utc)
    return value.astimezone(dt_timezone.utc).isoformat().replace("+00:00", "Z")


def serialize_user(user):
    return {
        "id": user.id,
        "name": user.first_name,
        "email": user.email,
    }


def serialize_session_summary(session):
    return {
        "id": session.id,
        "status": session.status,
        "overall_score": session.overall_score,
        "created_at": iso_datetime(session.created_at),
    }


def serialize_session_detail(session):
    report = session.report if isinstance(session.report, dict) else {}
    audio = session.audio if isinstance(session.audio, dict) else {}

    subscores = report.get("subscores")
    if not isinstance(subscores, dict):
        subscores = {}

    explanation = report.get("explanation")
    if not isinstance(explanation, list):
        explanation = []

    tips = report.get("tips")
    if not isinstance(tips, list):
        tips = []

    model_version = report.get("model_version")
    if not isinstance(model_version, str):
        model_version = ""

    # Provide a protected endpoint for retrieving the original recording.
    media_url = (
        f"/api/sessions/{session.id}/media"
        if session.recording
        else ""
    )

    return {
        "id": session.id,
        "status": session.status,
        "created_at": iso_datetime(session.created_at),
        "duration": session.duration,
        "overall_score": session.overall_score,
        "subscores": subscores,
        "explanation": explanation,
        "tips": tips,
        "model_version": model_version,
        "audio": audio,
        "error": session.error or "",
        "media_url": media_url,
    }
