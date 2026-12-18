"""Make every API error a JSON {"detail": "..."} response."""
import logging

from django.http.request import RequestDataTooBig
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler

logger = logging.getLogger(__name__)


def _flatten_errors(data):
    """Turn DRF's error structures into one readable sentence."""
    if data is None:
        return ""
    if isinstance(data, str):
        return data.strip()
    if isinstance(data, (list, tuple)):
        return " ".join(part for part in (_flatten_errors(item) for item in data) if part)
    if isinstance(data, dict):
        if set(data.keys()) == {"detail"}:
            return _flatten_errors(data["detail"])
        parts = []
        for key, value in data.items():
            message = _flatten_errors(value)
            if not message:
                continue
            if key in {"detail", "non_field_errors"}:
                parts.append(message)
            else:
                parts.append(f"{key}: {message}")
        return " ".join(parts)
    return str(data).strip()


def api_exception_handler(exc, context):
    """DRF exception handler that always returns {"detail": "..."}."""
    if isinstance(exc, RequestDataTooBig):
        return Response(
            {"detail": "The upload is too large. The maximum size is 200 MB."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    response = exception_handler(exc, context)

    if response is None:
        request = context.get("request")
        logger.exception(
            "Unhandled API error on %s %s",
            getattr(request, "method", "?"),
            getattr(request, "path", "?"),
        )
        return Response(
            {"detail": "An unexpected server error occurred. Please try again."},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

    message = _flatten_errors(response.data) or "The request could not be processed."
    response.data = {"detail": message}
    return response
