
"""API views for SpeakerScore: auth, sessions, dashboard stats, health."""
import logging
import math
import mimetypes
import os
import uuid
from collections.abc import Mapping

import requests
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.files.base import ContentFile
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import (
    FileResponse,
    HttpResponseNotFound,
    HttpResponseServerError,
    JsonResponse,
)
from rest_framework import status
from rest_framework.authentication import TokenAuthentication
from rest_framework.authtoken.models import Token
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Session
from .serializers import (
    serialize_session_detail,
    serialize_session_summary,
    serialize_user,
)

logger = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 200 * 1024 * 1024
ML_REQUEST_TIMEOUT = 300


def error_response(message, status_code):
    return Response({"detail": message}, status=status_code)


class PublicAPIView(APIView):
    """Endpoint that does not require (or even read) a token."""

    authentication_classes = []
    permission_classes = [AllowAny]


class ProtectedAPIView(APIView):
    """Endpoint that requires Authorization: Token <token>."""

    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAuthenticated]


# ---------------------------------------------------------------------------
# Non-view JSON error handlers
# ---------------------------------------------------------------------------

def api_not_found(request, *args, **kwargs):
    return JsonResponse({"detail": "Not found."}, status=404)


def _is_api_path(request):
    path = getattr(request, "path", "") or ""
    return path == "/api" or path.startswith("/api/")


def handler404(request, exception=None):
    if _is_api_path(request):
        return JsonResponse({"detail": "Not found."}, status=404)
    return HttpResponseNotFound("Not found.")


def handler500(request):
    if _is_api_path(request):
        return JsonResponse(
            {"detail": "An unexpected server error occurred. Please try again."},
            status=500,
        )
    return HttpResponseServerError("Server error.")


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------

class HealthView(PublicAPIView):
    def get(self, request):
        return Response({"status": "ok"})


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------

class RegisterView(PublicAPIView):
    def post(self, request):
        data = request.data

        if not isinstance(data, Mapping):
            return error_response(
                "Invalid request body. Send a JSON object.", 400
            )

        name = data.get("name")
        email = data.get("email")
        password = data.get("password")

        if not all(
            isinstance(value, str)
            for value in (name, email, password)
        ):
            return error_response(
                "Name, email and password are required.", 400
            )

        name = name.strip()
        email = email.strip().lower()

        if not name or not email or not password:
            return error_response(
                "Name, email and password are required.", 400
            )

        if len(password) < 6:
            return error_response(
                "Password must be at least 6 characters.", 400
            )

        User = get_user_model()

        if len(name) > User._meta.get_field("first_name").max_length:
            return error_response("Name is too long.", 400)

        try:
            validate_email(email)
        except DjangoValidationError:
            return error_response("Enter a valid email address.", 400)

        max_username_length = User._meta.get_field("username").max_length
        max_email_length = User._meta.get_field("email").max_length

        if (
            len(email) > max_username_length
            or len(email) > max_email_length
        ):
            return error_response("Enter a valid email address.", 400)

        try:
            with transaction.atomic():
                if User.objects.filter(
                    Q(username=email) | Q(email__iexact=email)
                ).exists():
                    return error_response(
                        "An account with this email already exists.", 400
                    )

                user = User.objects.create_user(
                    username=email,
                    email=email,
                    password=password,
                    first_name=name,
                )

                token, _ = Token.objects.get_or_create(user=user)

        except IntegrityError:
            return error_response(
                "An account with this email already exists.", 400
            )

        return Response(
            {
                "token": token.key,
                "user": serialize_user(user),
            },
            status=status.HTTP_201_CREATED,
        )


class LoginView(PublicAPIView):
    INVALID_CREDENTIALS = "Invalid email or password."

    def post(self, request):
        data = request.data

        if not isinstance(data, Mapping):
            return error_response(
                "Invalid request body. Send a JSON object.", 400
            )

        email = data.get("email")
        password = data.get("password")

        if not isinstance(email, str) or not isinstance(password, str):
            return error_response(
                "Email and password are required.", 400
            )

        email = email.strip().lower()

        if not email or not password:
            return error_response(
                "Email and password are required.", 400
            )

        User = get_user_model()

        user = (
            User.objects.filter(
                Q(username=email) | Q(email__iexact=email)
            )
            .order_by("id")
            .first()
        )

        if (
            user is None
            or not user.is_active
            or not user.check_password(password)
        ):
            return error_response(self.INVALID_CREDENTIALS, 401)

        token, _ = Token.objects.get_or_create(user=user)

        return Response(
            {
                "token": token.key,
                "user": serialize_user(user),
            }
        )


# ---------------------------------------------------------------------------
# ML service helpers
# ---------------------------------------------------------------------------

def _is_number(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _ml_filename(original_name):
    """Return a safe base filename that always ends in .webm."""
    name = os.path.basename(
        (original_name or "").replace("\\", "/")
    ).strip()

    if not name:
        return "recording.webm"

    root, extension = os.path.splitext(name)

    if extension.lower() != ".webm":
        root = root or "recording"
        name = root + ".webm"

    return name


def _stored_recording_filename(original_name):
    """Generate a unique safe filename while preserving its extension."""
    name = os.path.basename(
        (original_name or "").replace("\\", "/")
    ).strip()

    _, extension = os.path.splitext(name)

    if (
        not extension
        or len(extension) > 11
        or not extension[1:].isascii()
        or not extension[1:].isalnum()
    ):
        extension = ".webm"

    return f"{uuid.uuid4().hex}{extension.lower()}"


def _ml_error_message(response):
    """Readable error for a non-2xx ML response."""
    detail = ""

    try:
        body = response.json()

        if isinstance(body, Mapping):
            raw_detail = body.get("detail")

            if isinstance(raw_detail, str):
                detail = raw_detail.strip()
            elif isinstance(raw_detail, list):
                detail = " ".join(
                    str(item) for item in raw_detail
                ).strip()

    except Exception:
        detail = ""

    code = getattr(response, "status_code", None)

    if detail:
        return (
            "The analysis service could not process this recording: "
            f"{detail[:300]}"
        )

    if isinstance(code, int) and code >= 500:
        return (
            "The analysis service ran into a problem. "
            "Please try again in a moment."
        )

    return (
        f"The analysis service rejected the recording "
        f"(status {code}). Please try again."
    )


def _parse_ml_result(payload):
    """Validate the ML response and return the pieces we store, or None."""
    if not isinstance(payload, Mapping):
        return None

    audio = payload.get("audio")
    scores = payload.get("scores")

    if not isinstance(audio, Mapping) or not isinstance(scores, Mapping):
        return None

    overall = scores.get("overall")
    subscores = scores.get("subscores")

    if not _is_number(overall) or not isinstance(subscores, Mapping):
        return None

    clean_subscores = {}

    for key in ("pace", "clarity", "energy"):
        value = subscores.get(key)

        if not _is_number(value):
            return None

        clean_subscores[key] = float(value)

    duration = payload.get("duration")

    if duration is not None and not _is_number(duration):
        return None

    if _is_number(duration) and duration < 0:
        return None

    explanation = scores.get("explanation", [])

    if not isinstance(explanation, list):
        explanation = []

    tips = scores.get("tips", [])

    if not isinstance(tips, list):
        tips = []

    model_version = scores.get("model_version", "")

    if not isinstance(model_version, str):
        model_version = ""

    return {
        "duration": float(duration) if _is_number(duration) else None,
        "audio": dict(audio),
        "overall": float(overall),
        "subscores": clean_subscores,
        "explanation": explanation,
        "tips": tips,
        "model_version": model_version.strip(),
    }


def _mark_failed(session, message):
    """Store a readable failure without deleting the saved recording."""
    session.status = Session.Status.FAILED
    session.duration = None
    session.overall_score = None
    session.audio = {}

    session.report = {
        "subscores": {},
        "explanation": [],
        "tips": [],
        "model_version": "",
    }

    session.error = message

    session.save(
        update_fields=[
            "status",
            "duration",
            "overall_score",
            "audio",
            "report",
            "error",
        ]
    )

    return Response(
        serialize_session_detail(session),
        status=status.HTTP_201_CREATED,
    )


# ---------------------------------------------------------------------------
# Sessions
# ---------------------------------------------------------------------------

class SessionListCreateView(ProtectedAPIView):

    def get(self, request):
        sessions = Session.objects.filter(
            user=request.user
        ).order_by("-created_at", "-id")

        return Response(
            [serialize_session_summary(item) for item in sessions]
        )

    def post(self, request):
        video = request.FILES.get("video")

        if video is None:
            return error_response(
                "No video file was uploaded. "
                "Send the recording in the 'video' field.",
                400,
            )

        if video.size == 0:
            return error_response(
                "The uploaded video file is empty.", 400
            )

        if video.size > MAX_UPLOAD_BYTES:
            return error_response(
                "The uploaded video is too large. "
                "The maximum size is 200 MB.",
                400,
            )

        # Create the session before analysis so failed analysis is recorded.
        session = Session.objects.create(
            user=request.user,
            status=Session.Status.FAILED,
            error="",
        )

        try:
            try:
                video.seek(0)
            except Exception:
                pass

            content = video.read()

        except Exception:
            logger.exception(
                "Could not read the uploaded video for session %s",
                session.pk,
            )

            return _mark_failed(
                session,
                "Could not read the uploaded video. Please try again.",
            )

        # Save the original recording BEFORE calling the ML service.
        # The saved file remains available even if analysis fails.
        try:
            recording_name = _stored_recording_filename(
                getattr(video, "name", "")
            )

            session.recording.save(
                recording_name,
                ContentFile(content),
                save=True,
            )

        except Exception:
            logger.exception(
                "Could not save the uploaded recording for session %s",
                session.pk,
            )

            return _mark_failed(
                session,
                "Could not save the uploaded recording. Please try again.",
            )

        # The ML service expects a .webm filename.
        # The original file extension is preserved in permanent storage.
        filename = _ml_filename(getattr(video, "name", ""))

        content_type = (
            getattr(video, "content_type", None) or "video/webm"
        )

        analyze_url = (
            f"{settings.ML_SERVICE_URL.rstrip('/')}/analyze"
        )

        try:
            ml_response = requests.post(
                analyze_url,
                files={
                    "file": (filename, content, content_type)
                },
                timeout=ML_REQUEST_TIMEOUT,
            )

        except requests.exceptions.Timeout:
            return _mark_failed(
                session,
                "The analysis service took too long to respond. "
                "Please try again.",
            )

        except requests.exceptions.ConnectionError:
            return _mark_failed(
                session,
                "Could not reach the analysis service. "
                "Please try again in a moment.",
            )

        except requests.exceptions.RequestException:
            return _mark_failed(
                session,
                "Could not send the recording to the analysis service. "
                "Please try again.",
            )

        except Exception:
            logger.exception(
                "Unexpected error calling the ML service for session %s",
                session.pk,
            )

            return _mark_failed(
                session,
                "Something went wrong while contacting the "
                "analysis service. Please try again.",
            )

        if not (
            200 <= getattr(ml_response, "status_code", 0) < 300
        ):
            return _mark_failed(
                session,
                _ml_error_message(ml_response),
            )

        try:
            payload = ml_response.json()

        except Exception:
            return _mark_failed(
                session,
                "The analysis service returned an unreadable response. "
                "Please try again.",
            )

        parsed = _parse_ml_result(payload)

        if parsed is None:
            return _mark_failed(
                session,
                "The analysis service returned an incomplete result. "
                "Please try again.",
            )

        session.status = Session.Status.DONE
        session.duration = parsed["duration"]
        session.overall_score = parsed["overall"]
        session.audio = parsed["audio"]

        session.report = {
            "subscores": parsed["subscores"],
            "explanation": parsed["explanation"],
            "tips": parsed["tips"],
            "model_version": parsed["model_version"],
        }

        session.error = ""

        session.save(
            update_fields=[
                "status",
                "duration",
                "overall_score",
                "audio",
                "report",
                "error",
            ]
        )

        return Response(
            serialize_session_detail(session),
            status=status.HTTP_201_CREATED,
        )


class SessionDetailView(ProtectedAPIView):

    def get(self, request, pk):
        pk = int(pk)

        if pk < 1 or pk > 9223372036854775807:
            return error_response("Session not found.", 404)

        session = Session.objects.filter(
            pk=pk,
            user=request.user,
        ).first()

        if session is None:
            return error_response("Session not found.", 404)

        return Response(serialize_session_detail(session))


# ---------------------------------------------------------------------------
# Protected recording playback
# ---------------------------------------------------------------------------

class SessionMediaView(ProtectedAPIView):
    """Stream the original recording to its authenticated owner."""

    # Explicit MIME mappings for extensions that may be missing from
    # the system MIME database in python:3.11-slim.
    MEDIA_CONTENT_TYPES = {
        ".m4a": "audio/mp4",
        ".ogg": "audio/ogg",
        ".aac": "audio/aac",
        ".flac": "audio/flac",
        ".mkv": "video/x-matroska",
    }

    def get(self, request, pk):
        pk = int(pk)

        if pk < 1 or pk > 9223372036854775807:
            return error_response("Recording not found.", 404)

        # Only the recording owner can access the file.
        session = Session.objects.filter(
            pk=pk,
            user=request.user,
        ).first()

        if session is None or not session.recording:
            return error_response("Recording not found.", 404)

        try:
            recording_file = session.recording.open("rb")

        except (FileNotFoundError, OSError, ValueError):
            return error_response("Recording not found.", 404)

        filename = (
            os.path.basename(session.recording.name) or "recording"
        )

        extension = os.path.splitext(filename)[1].lower()

        # First use our explicit extension map.
        content_type = self.MEDIA_CONTENT_TYPES.get(extension)

        # Fall back to Python's MIME detection for other extensions.
        if content_type is None:
            content_type, _ = mimetypes.guess_type(filename)

        response = FileResponse(
            recording_file,
            as_attachment=False,
            filename=filename,
            content_type=content_type or "application/octet-stream",
        )

        # Prevent private recordings from being stored in shared caches.
        response["Cache-Control"] = "private, no-store"

        return response


# ---------------------------------------------------------------------------
# Dashboard stats
# ---------------------------------------------------------------------------

class DashboardStatsView(ProtectedAPIView):

    def get(self, request):
        user_sessions = Session.objects.filter(user=request.user)
        total_sessions = user_sessions.count()

        done_sessions = list(
            user_sessions.filter(
                status=Session.Status.DONE
            ).only(
                "overall_score",
                "report",
            )
        )

        scores = [
            float(item.overall_score)
            for item in done_sessions
            if _is_number(item.overall_score)
        ]

        average_score = (
            round(sum(scores) / len(scores), 1)
            if scores
            else None
        )

        best_score = max(scores) if scores else None

        totals = {
            "pace": [],
            "clarity": [],
            "energy": [],
        }

        for item in done_sessions:
            report = (
                item.report
                if isinstance(item.report, dict)
                else {}
            )

            subscores = report.get("subscores")

            if not isinstance(subscores, dict):
                continue

            for key in totals:
                value = subscores.get(key)

                if _is_number(value):
                    totals[key].append(float(value))

        subscore_averages = {}

        for key in ("pace", "clarity", "energy"):
            values = totals[key]

            if values:
                subscore_averages[key] = round(
                    sum(values) / len(values),
                    1,
                )

        return Response(
            {
                "total_sessions": total_sessions,
                "average_score": average_score,
                "best_score": best_score,
                "subscore_averages": subscore_averages,
            }
        )
