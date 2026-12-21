
"""API tests for the SpeakerScore backend (run: python manage.py test)."""
from datetime import timedelta
import tempfile
from unittest.mock import patch

import requests
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from .models import Session

User = get_user_model()


def sample_ml_payload(overall=78.4, model_version="model-a-v1"):
    """A complete /analyze response matching the shared contract."""
    return {
        "duration": 58.4,
        "audio": {
            "transcript": "Hello everyone, today I will show you SpeakerScore.",
            "wpm": 142.0,
            "filler_count": 3,
            "filler_rate": 2.1,
            "pause_count_per_min": 4.1,
            "mean_pause_sec": 0.8,
            "max_pause_sec": 1.6,
            "speech_ratio": 0.81,
            "pitch_std": 31.0,
            "energy_std": 6.1,
            "vocal_confidence": 0.64,
        },
        "scores": {
            "overall": overall,
            "subscores": {
                "pace": 86.0,
                "clarity": 74.2,
                "energy": 81.0,
            },
            "explanation": [
                {
                    "factor": "Pace",
                    "value": "142 words/min",
                    "score": 86.0,
                    "impact": "positive",
                    "text": "Comfortable pace for a talk.",
                }
            ],
            "tips": [
                "Replace filler words with a short pause."
            ],
            "model_version": model_version,
        },
    }


class FakeMLResponse:
    def __init__(self, status_code=200, payload=None, json_error=False):
        self.status_code = status_code
        self._payload = payload
        self._json_error = json_error

    def json(self):
        if self._json_error:
            raise ValueError("Response is not valid JSON")
        return self._payload


class BaseApiTestCase(TestCase):

    def setUp(self):
        self.client = APIClient()

    def make_user(self, email, name="Test User", password="secret123"):
        user = User.objects.create_user(
            username=email.lower(),
            email=email.lower(),
            password=password,
            first_name=name,
        )

        token, _ = Token.objects.get_or_create(user=user)

        return user, token

    def auth(self, token):
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Token {token.key}"
        )

    def logout(self):
        self.client.credentials()


class HealthTests(BaseApiTestCase):

    def test_health_is_public(self):
        response = self.client.get("/api/health")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})
        self.assertEqual(
            response["Content-Type"].split(";")[0],
            "application/json",
        )

    def test_health_accepts_trailing_slash(self):
        response = self.client.get("/api/health/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_wrong_method_is_json_detail(self):
        response = self.client.post("/api/health")

        self.assertEqual(response.status_code, 405)
        self.assertIsInstance(response.json().get("detail"), str)

    def test_unknown_api_path_is_json_404(self):
        for path in ("/api/does-not-exist", "/api/", "/api"):
            response = self.client.get(path)

            self.assertEqual(response.status_code, 404, path)
            self.assertIsInstance(
                response.json().get("detail"),
                str,
                path,
            )

    @override_settings(CORS_ALLOW_ALL_ORIGINS=True)
    def test_cors_header_present_for_frontend_origin(self):
        response = self.client.get(
            "/api/health",
            HTTP_ORIGIN="http://localhost:3000",
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("Access-Control-Allow-Origin", response)


class AuthTests(BaseApiTestCase):

    def test_register_success(self):
        response = self.client.post(
            "/api/auth/register",
            {
                "name": "  Ayesha Rahman ",
                "email": "  Ayesha@Example.COM ",
                "password": "secret123",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)

        body = response.json()

        self.assertEqual(set(body.keys()), {"token", "user"})
        self.assertTrue(body["token"])
        self.assertEqual(
            set(body["user"].keys()),
            {"id", "name", "email"},
        )
        self.assertEqual(body["user"]["name"], "Ayesha Rahman")
        self.assertEqual(
            body["user"]["email"],
            "ayesha@example.com",
        )

        user = User.objects.get(pk=body["user"]["id"])

        self.assertEqual(user.username, "ayesha@example.com")
        self.assertEqual(user.email, "ayesha@example.com")
        self.assertEqual(user.first_name, "Ayesha Rahman")
        self.assertTrue(user.check_password("secret123"))
        self.assertNotEqual(user.password, "secret123")
        self.assertEqual(
            Token.objects.get(user=user).key,
            body["token"],
        )

    def test_register_duplicate_email_is_rejected_case_insensitively(self):
        first = self.client.post(
            "/api/auth/register",
            {
                "name": "One",
                "email": "dup@example.com",
                "password": "secret123",
            },
            format="json",
        )

        self.assertEqual(first.status_code, 201)

        second = self.client.post(
            "/api/auth/register",
            {
                "name": "Two",
                "email": "DUP@Example.com",
                "password": "another123",
            },
            format="json",
        )

        self.assertEqual(second.status_code, 400)
        self.assertEqual(
            second.json()["detail"],
            "An account with this email already exists.",
        )
        self.assertEqual(User.objects.count(), 1)

    def test_register_validation_errors(self):
        cases = [
            {"email": "a@example.com", "password": "secret123"},
            {"name": "A", "password": "secret123"},
            {"name": "A", "email": "a@example.com"},
            {
                "name": "  ",
                "email": "a@example.com",
                "password": "secret123",
            },
            {
                "name": "A",
                "email": "not-an-email",
                "password": "secret123",
            },
            {
                "name": "A",
                "email": "a@example.com",
                "password": "12345",
            },
            {
                "name": 123,
                "email": "a@example.com",
                "password": "secret123",
            },
        ]

        for payload in cases:
            response = self.client.post(
                "/api/auth/register",
                payload,
                format="json",
            )

            self.assertEqual(response.status_code, 400, payload)

            body = response.json()

            self.assertEqual(set(body.keys()), {"detail"}, payload)
            self.assertIsInstance(body["detail"], str)
            self.assertTrue(body["detail"].strip())

        self.assertEqual(User.objects.count(), 0)

    def test_register_rejects_non_object_json_and_malformed_json(self):
        response = self.client.post(
            "/api/auth/register",
            ["a", "b"],
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIsInstance(response.json()["detail"], str)

        response = self.client.post(
            "/api/auth/register",
            data="{not valid json",
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIsInstance(response.json()["detail"], str)

    def test_login_success_reuses_token(self):
        registered = self.client.post(
            "/api/auth/register",
            {
                "name": "Login User",
                "email": "login@example.com",
                "password": "secret123",
            },
            format="json",
        ).json()

        response = self.client.post(
            "/api/auth/login",
            {
                "email": "  LOGIN@example.com ",
                "password": "secret123",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)

        body = response.json()

        self.assertEqual(set(body.keys()), {"token", "user"})
        self.assertEqual(body["token"], registered["token"])
        self.assertEqual(body["user"], registered["user"])

    def test_login_wrong_password_or_unknown_email_is_401(self):
        self.make_user("known@example.com", password="secret123")

        wrong_password = self.client.post(
            "/api/auth/login",
            {
                "email": "known@example.com",
                "password": "wrong-password",
            },
            format="json",
        )

        self.assertEqual(wrong_password.status_code, 401)
        self.assertEqual(
            wrong_password.json(),
            {"detail": "Invalid email or password."},
        )

        unknown = self.client.post(
            "/api/auth/login",
            {
                "email": "nobody@example.com",
                "password": "secret123",
            },
            format="json",
        )

        self.assertEqual(unknown.status_code, 401)
        self.assertEqual(
            unknown.json(),
            {"detail": "Invalid email or password."},
        )

    def test_login_missing_fields_is_400_detail(self):
        response = self.client.post(
            "/api/auth/login",
            {"email": "a@example.com"},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIsInstance(response.json()["detail"], str)


class ProtectionTests(BaseApiTestCase):

    def test_protected_endpoints_require_token(self):
        requests_to_try = [
            ("get", "/api/sessions"),
            ("post", "/api/sessions"),
            ("get", "/api/sessions/1"),
            ("get", "/api/dashboard/stats"),
        ]

        for method, path in requests_to_try:
            response = getattr(self.client, method)(path)

            self.assertEqual(
                response.status_code,
                401,
                f"{method} {path}",
            )

            body = response.json()

            self.assertEqual(set(body.keys()), {"detail"})
            self.assertIsInstance(body["detail"], str)

    def test_invalid_token_is_401_json(self):
        self.client.credentials(
            HTTP_AUTHORIZATION="Token not-a-real-token"
        )

        response = self.client.get("/api/sessions")

        self.assertEqual(response.status_code, 401)
        self.assertEqual(set(response.json().keys()), {"detail"})

    def test_non_token_auth_scheme_rejected(self):
        user, token = self.make_user("plain@example.com")

        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {token.key}"
        )

        response = self.client.get("/api/dashboard/stats")

        self.assertEqual(response.status_code, 401)
        self.assertIsInstance(response.json()["detail"], str)


@override_settings(ML_SERVICE_URL="http://ml.test")
class SessionApiTests(BaseApiTestCase):

    def setUp(self):
        super().setUp()

        # Store test recordings in a temporary directory.
        self._media_temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._media_temp_dir.cleanup)

        media_settings = override_settings(
            MEDIA_ROOT=self._media_temp_dir.name
        )
        media_settings.enable()
        self.addCleanup(media_settings.disable)

        self.user, self.token = self.make_user(
            "speaker@example.com",
            name="Speaker One",
        )

        self.other_user, self.other_token = self.make_user(
            "other@example.com",
            name="Other User",
        )

        self.auth(self.token)

    def upload(
        self,
        name="talk-123.webm",
        content=b"fake webm bytes",
        content_type="video/webm",
        field="video",
    ):
        from django.core.files.uploadedfile import SimpleUploadedFile

        uploaded = SimpleUploadedFile(
            name,
            content,
            content_type=content_type,
        )

        return self.client.post(
            "/api/sessions",
            {field: uploaded},
            format="multipart",
        )

    def test_upload_missing_file_is_400(self):
        with patch("api.views.requests.post") as mock_post:
            response = self.client.post(
                "/api/sessions",
                {},
                format="multipart",
            )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(set(response.json().keys()), {"detail"})
        self.assertEqual(Session.objects.count(), 0)
        mock_post.assert_not_called()

    def test_upload_wrong_field_name_is_400(self):
        with patch("api.views.requests.post") as mock_post:
            response = self.upload(field="file")

        self.assertEqual(response.status_code, 400)
        self.assertIsInstance(response.json()["detail"], str)
        self.assertEqual(Session.objects.count(), 0)
        mock_post.assert_not_called()

    def test_upload_empty_file_is_400(self):
        with patch("api.views.requests.post") as mock_post:
            response = self.upload(
                name="empty.webm",
                content=b"",
            )

        self.assertEqual(response.status_code, 400)
        self.assertIsInstance(response.json()["detail"], str)
        self.assertEqual(Session.objects.count(), 0)
        mock_post.assert_not_called()

    def test_upload_over_size_limit_is_400(self):
        with patch("api.views.MAX_UPLOAD_BYTES", 5), patch(
            "api.views.requests.post"
        ) as mock_post:
            response = self.upload(content=b"123456")

        self.assertEqual(response.status_code, 400)
        self.assertIsInstance(response.json()["detail"], str)
        self.assertEqual(Session.objects.count(), 0)
        mock_post.assert_not_called()

    def test_upload_requires_authentication(self):
        self.logout()

        with patch("api.views.requests.post") as mock_post:
            response = self.upload()

        self.assertEqual(response.status_code, 401)
        self.assertEqual(Session.objects.count(), 0)
        mock_post.assert_not_called()

    def test_upload_success_stores_and_returns_full_detail(self):
        payload = sample_ml_payload()
        fake = FakeMLResponse(200, payload)

        with patch(
            "api.views.requests.post",
            return_value=fake,
        ) as mock_post:
            response = self.upload()

        self.assertEqual(response.status_code, 201)

        body = response.json()

        self.assertEqual(
            list(body.keys()),
            [
                "id",
                "status",
                "created_at",
                "duration",
                "overall_score",
                "subscores",
                "explanation",
                "tips",
                "model_version",
                "audio",
                "error",
                "media_url",
            ],
        )

        self.assertEqual(body["status"], "done")
        self.assertIsInstance(body["id"], int)
        self.assertTrue(body["created_at"].endswith("Z"))
        self.assertEqual(body["duration"], 58.4)
        self.assertEqual(body["overall_score"], 78.4)

        self.assertEqual(
            body["subscores"],
            {
                "pace": 86.0,
                "clarity": 74.2,
                "energy": 81.0,
            },
        )

        self.assertEqual(
            body["explanation"],
            payload["scores"]["explanation"],
        )
        self.assertEqual(body["tips"], payload["scores"]["tips"])
        self.assertEqual(body["model_version"], "model-a-v1")
        self.assertEqual(body["audio"], payload["audio"])
        self.assertEqual(body["error"], "")

        self.assertEqual(
            body["media_url"],
            f"/api/sessions/{body['id']}/media",
        )

        session = Session.objects.get(pk=body["id"])

        self.assertTrue(session.recording)
        self.assertTrue(
            session.recording.storage.exists(session.recording.name)
        )
        self.assertEqual(session.user, self.user)
        self.assertEqual(session.status, "done")
        self.assertEqual(session.duration, 58.4)
        self.assertEqual(session.overall_score, 78.4)
        self.assertEqual(session.audio, payload["audio"])

        self.assertEqual(
            session.report,
            {
                "subscores": {
                    "pace": 86.0,
                    "clarity": 74.2,
                    "energy": 81.0,
                },
                "explanation": payload["scores"]["explanation"],
                "tips": payload["scores"]["tips"],
                "model_version": "model-a-v1",
            },
        )

        self.assertEqual(session.error, "")

        # Verify the request sent to the ML service.
        mock_post.assert_called_once()

        args, kwargs = mock_post.call_args

        self.assertEqual(args[0], "http://ml.test/analyze")
        self.assertEqual(kwargs["timeout"], 300)
        self.assertIn("file", kwargs["files"])
        self.assertNotIn("video", kwargs["files"])

        filename, content, content_type = kwargs["files"]["file"]

        self.assertTrue(filename.endswith(".webm"))
        self.assertEqual(content, b"fake webm bytes")
        self.assertEqual(content_type, "video/webm")

    def test_upload_to_ml_always_uses_webm_filename_and_original_content_type(self):
        fake = FakeMLResponse(200, sample_ml_payload())

        with patch(
            "api.views.requests.post",
            return_value=fake,
        ) as mock_post:
            response = self.upload(
                name="talk-123.mp4",
                content=b"mp4 bytes",
                content_type="video/mp4",
            )

        self.assertEqual(response.status_code, 201)

        filename, content, content_type = (
            mock_post.call_args.kwargs["files"]["file"]
        )

        self.assertEqual(filename, "talk-123.webm")
        self.assertEqual(content, b"mp4 bytes")
        self.assertEqual(content_type, "video/mp4")

        session = Session.objects.get(pk=response.json()["id"])
        self.assertTrue(session.recording.name.endswith(".mp4"))

    def test_upload_ml_connection_error_returns_failed_session(self):
        with patch(
            "api.views.requests.post",
            side_effect=requests.exceptions.ConnectionError(
                "connection refused"
            ),
        ):
            response = self.upload()

        self.assertEqual(response.status_code, 201)

        body = response.json()

        self.assertEqual(body["status"], "failed")
        self.assertIsNone(body["duration"])
        self.assertIsNone(body["overall_score"])
        self.assertEqual(body["subscores"], {})
        self.assertEqual(body["explanation"], [])
        self.assertEqual(body["tips"], [])
        self.assertEqual(body["audio"], {})
        self.assertEqual(body["model_version"], "")
        self.assertIsInstance(body["error"], str)
        self.assertTrue(body["error"].strip())

        self.assertEqual(
            set(body.keys()),
            {
                "id",
                "status",
                "created_at",
                "duration",
                "overall_score",
                "subscores",
                "explanation",
                "tips",
                "model_version",
                "audio",
                "error",
                "media_url",
            },
        )

        self.assertEqual(Session.objects.count(), 1)

        session = Session.objects.get(pk=body["id"])

        self.assertEqual(session.user, self.user)
        self.assertEqual(session.status, "failed")
        self.assertIsNone(session.duration)
        self.assertIsNone(session.overall_score)
        self.assertEqual(session.error, body["error"])
        self.assertTrue(session.recording)

        self.assertTrue(
            session.recording.storage.exists(session.recording.name)
        )

        self.assertTrue(body["media_url"])

    def test_upload_ml_timeout_returns_failed_session(self):
        with patch(
            "api.views.requests.post",
            side_effect=requests.exceptions.Timeout("timed out"),
        ):
            response = self.upload()

        self.assertEqual(response.status_code, 201)

        body = response.json()

        self.assertEqual(body["status"], "failed")
        self.assertTrue(body["error"])
        self.assertEqual(Session.objects.count(), 1)

    def test_upload_ml_non_2xx_returns_failed_session_with_readable_error(self):
        fake = FakeMLResponse(
            422,
            {"detail": "Could not decode the recording."},
        )

        with patch(
            "api.views.requests.post",
            return_value=fake,
        ):
            response = self.upload()

        self.assertEqual(response.status_code, 201)

        body = response.json()

        self.assertEqual(body["status"], "failed")
        self.assertIn(
            "Could not decode the recording.",
            body["error"],
        )
        self.assertEqual(Session.objects.count(), 1)

        fake = FakeMLResponse(500, json_error=True)

        with patch(
            "api.views.requests.post",
            return_value=fake,
        ):
            response = self.upload()

        self.assertEqual(response.status_code, 201)

        body = response.json()

        self.assertEqual(body["status"], "failed")
        self.assertTrue(body["error"])
        self.assertEqual(Session.objects.count(), 2)

    def test_upload_ml_unreadable_json_returns_failed_session(self):
        fake = FakeMLResponse(200, json_error=True)

        with patch(
            "api.views.requests.post",
            return_value=fake,
        ):
            response = self.upload()

        self.assertEqual(response.status_code, 201)

        body = response.json()

        self.assertEqual(body["status"], "failed")
        self.assertIsNone(body["overall_score"])
        self.assertTrue(body["error"])

    def test_upload_ml_incomplete_json_returns_failed_session(self):
        for bad_payload in (
            {"foo": "bar"},
            {
                "duration": 10,
                "audio": {},
                "scores": {"overall": 80},
            },
            {
                "duration": "ten",
                "audio": {},
                "scores": {
                    "overall": 80,
                    "subscores": {
                        "pace": 1,
                        "clarity": 2,
                        "energy": 3,
                    },
                },
            },
        ):
            fake = FakeMLResponse(200, bad_payload)

            with patch(
                "api.views.requests.post",
                return_value=fake,
            ):
                response = self.upload()

            self.assertEqual(response.status_code, 201, bad_payload)

            body = response.json()

            self.assertEqual(body["status"], "failed", bad_payload)
            self.assertTrue(body["error"], bad_payload)
            self.assertEqual(body["subscores"], {})
            self.assertEqual(body["audio"], {})

        self.assertEqual(Session.objects.count(), 3)

    # ------------------------------------------------------------------
    # Recording storage and playback tests
    # ------------------------------------------------------------------

    def test_owner_can_retrieve_saved_recording(self):
        fake = FakeMLResponse(200, sample_ml_payload())

        with patch(
            "api.views.requests.post",
            return_value=fake,
        ):
            created = self.upload(
                name="speech.webm",
                content=b"original recording bytes",
            ).json()

        self.assertEqual(
            created["media_url"],
            f"/api/sessions/{created['id']}/media",
        )

        session = Session.objects.get(pk=created["id"])

        self.assertTrue(
            session.recording.storage.exists(session.recording.name)
        )

        response = self.client.get(created["media_url"])

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "video/webm")

        self.assertTrue(
            response["Content-Disposition"].startswith("inline")
        )

        self.assertEqual(
            b"".join(response.streaming_content),
            b"original recording bytes",
        )

    def test_recording_endpoint_requires_authentication(self):
        session = Session.objects.create(
            user=self.user,
            status="failed",
        )

        self.logout()

        response = self.client.get(
            f"/api/sessions/{session.pk}/media"
        )

        self.assertEqual(response.status_code, 401)

    def test_other_user_cannot_access_recording(self):
        fake = FakeMLResponse(200, sample_ml_payload())

        with patch(
            "api.views.requests.post",
            return_value=fake,
        ):
            created = self.upload().json()

        self.auth(self.other_token)

        response = self.client.get(
            f"/api/sessions/{created['id']}/media"
        )

        self.assertEqual(response.status_code, 404)

        self.assertEqual(
            set(response.json().keys()),
            {"detail"},
        )

    def test_missing_recording_returns_404(self):
        # Existing session without a recording.
        session = Session.objects.create(
            user=self.user,
            status="failed",
        )

        response = self.client.get(
            f"/api/sessions/{session.pk}/media"
        )

        self.assertEqual(response.status_code, 404)

        # A database reference exists, but its physical file is missing.
        fake = FakeMLResponse(200, sample_ml_payload())

        with patch(
            "api.views.requests.post",
            return_value=fake,
        ):
            created = self.upload().json()

        session = Session.objects.get(pk=created["id"])

        session.recording.storage.delete(session.recording.name)

        response = self.client.get(
            f"/api/sessions/{session.pk}/media"
        )

        self.assertEqual(response.status_code, 404)

    def test_failed_analysis_keeps_recording_available(self):
        with patch(
            "api.views.requests.post",
            side_effect=requests.exceptions.ConnectionError(
                "ML service unavailable"
            ),
        ):
            response = self.upload(
                name="failed-recording.mp4",
                content=b"recording must remain available",
                content_type="video/mp4",
            )

        self.assertEqual(response.status_code, 201)

        body = response.json()

        self.assertEqual(body["status"], "failed")
        self.assertTrue(body["media_url"])

        session = Session.objects.get(pk=body["id"])

        self.assertTrue(session.recording)

        self.assertTrue(
            session.recording.storage.exists(session.recording.name)
        )

        media_response = self.client.get(body["media_url"])

        self.assertEqual(media_response.status_code, 200)

        self.assertEqual(
            b"".join(media_response.streaming_content),
            b"recording must remain available",
        )

    def test_old_session_without_recording_has_empty_media_url(self):
        session = Session.objects.create(
            user=self.user,
            status="failed",
            error="Old session without a recording.",
        )

        response = self.client.get(
            f"/api/sessions/{session.pk}"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["media_url"], "")

    def test_unknown_recording_extension_defaults_to_webm(self):
        fake = FakeMLResponse(200, sample_ml_payload())

        with patch(
            "api.views.requests.post",
            return_value=fake,
        ):
            response = self.upload(
                name="speech.unknown!",
                content=b"test recording",
            )

        self.assertEqual(response.status_code, 201)

        session = Session.objects.get(pk=response.json()["id"])

        self.assertTrue(session.recording.name.endswith(".webm"))

        self.assertTrue(
            session.recording.storage.exists(session.recording.name)
        )

    # ------------------------------------------------------------------
    # NEW: MIME content type tests
    # ------------------------------------------------------------------

    def test_recording_media_content_types_for_additional_extensions(self):
        test_cases = [
            ("speech.m4a", "audio/mp4"),
            ("speech.ogg", "audio/ogg"),
            ("speech.aac", "audio/aac"),
            ("speech.flac", "audio/flac"),
            ("speech.mkv", "video/x-matroska"),
        ]

        for filename, expected_type in test_cases:
            with self.subTest(filename=filename):
                fake = FakeMLResponse(200, sample_ml_payload())

                with patch(
                    "api.views.requests.post",
                    return_value=fake,
                ):
                    upload_response = self.upload(
                        name=filename,
                        content=b"test recording content",
                    )

                self.assertEqual(upload_response.status_code, 201)

                created = upload_response.json()

                response = self.client.get(created["media_url"])

                self.assertEqual(response.status_code, 200)

                self.assertEqual(
                    response["Content-Type"],
                    expected_type,
                )

                response.close()

    # ------------------------------------------------------------------
    # Session history and detail tests
    # ------------------------------------------------------------------

    def test_list_sessions_only_own_newest_first_and_exact_shape(self):
        base = timezone.now()

        first = Session.objects.create(
            user=self.user,
            status="done",
            overall_score=70.0,
            duration=30.0,
        )

        second = Session.objects.create(
            user=self.user,
            status="failed",
            overall_score=None,
            error="Failed.",
        )

        third = Session.objects.create(
            user=self.user,
            status="done",
            overall_score=90.0,
            duration=40.0,
        )

        Session.objects.filter(pk=first.pk).update(
            created_at=base - timedelta(minutes=3)
        )

        Session.objects.filter(pk=second.pk).update(
            created_at=base - timedelta(minutes=2)
        )

        Session.objects.filter(pk=third.pk).update(
            created_at=base - timedelta(minutes=1)
        )

        other_session = Session.objects.create(
            user=self.other_user,
            status="done",
            overall_score=99.0,
            duration=20.0,
        )

        response = self.client.get("/api/sessions")

        self.assertEqual(response.status_code, 200)

        body = response.json()

        self.assertIsInstance(body, list)

        self.assertEqual(
            [item["id"] for item in body],
            [third.pk, second.pk, first.pk],
        )

        self.assertNotIn(
            other_session.pk,
            [item["id"] for item in body],
        )

        for item in body:
            self.assertEqual(
                set(item.keys()),
                {
                    "id",
                    "status",
                    "overall_score",
                    "created_at",
                },
            )

            self.assertTrue(item["created_at"].endswith("Z"))

        self.assertEqual(body[0]["status"], "done")
        self.assertEqual(body[0]["overall_score"], 90.0)
        self.assertEqual(body[1]["status"], "failed")
        self.assertIsNone(body[1]["overall_score"])

    def test_session_detail_returns_exact_detail(self):
        payload = sample_ml_payload(overall=81.2)
        fake = FakeMLResponse(200, payload)

        with patch(
            "api.views.requests.post",
            return_value=fake,
        ):
            created = self.upload().json()

        response = self.client.get(
            f"/api/sessions/{created['id']}"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), created)

        response = self.client.get(
            f"/api/sessions/{created['id']}/"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), created)

    def test_session_detail_hides_other_users_session_and_unknown_ids(self):
        session = Session.objects.create(
            user=self.user,
            status="failed",
            error="Analysis failed.",
        )

        self.auth(self.other_token)

        response = self.client.get(
            f"/api/sessions/{session.pk}"
        )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(set(response.json().keys()), {"detail"})
        self.assertNotIn("status", response.json())

        response = self.client.get("/api/sessions/999999")

        self.assertEqual(response.status_code, 404)
        self.assertEqual(set(response.json().keys()), {"detail"})

        response = self.client.get("/api/sessions/not-a-number")

        self.assertEqual(response.status_code, 404)
        self.assertEqual(set(response.json().keys()), {"detail"})

        response = self.client.get(
            "/api/sessions/999999999999999999999999999999"
        )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(set(response.json().keys()), {"detail"})

        # Owner can still read it.
        self.auth(self.token)

        response = self.client.get(
            f"/api/sessions/{session.pk}"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "failed")

    def test_failed_session_detail_has_empty_analysis_fields(self):
        session = Session.objects.create(
            user=self.user,
            status="failed",
            error="ML service unavailable.",
        )

        response = self.client.get(
            f"/api/sessions/{session.pk}"
        )

        self.assertEqual(response.status_code, 200)

        body = response.json()

        self.assertEqual(body["status"], "failed")
        self.assertEqual(
            body["error"],
            "ML service unavailable.",
        )
        self.assertIsNone(body["duration"])
        self.assertIsNone(body["overall_score"])
        self.assertEqual(body["subscores"], {})
        self.assertEqual(body["explanation"], [])
        self.assertEqual(body["tips"], [])
        self.assertEqual(body["audio"], {})
        self.assertEqual(body["model_version"], "")
        self.assertEqual(body["media_url"], "")


class DashboardStatsTests(BaseApiTestCase):

    def setUp(self):
        super().setUp()

        self.user, self.token = self.make_user(
            "stats@example.com"
        )

        self.other_user, self.other_token = self.make_user(
            "stats-other@example.com"
        )

        self.auth(self.token)

    def make_done(
        self,
        user,
        overall,
        pace,
        clarity,
        energy,
        duration=30.0,
    ):
        return Session.objects.create(
            user=user,
            status="done",
            duration=duration,
            overall_score=overall,
            audio={"transcript": "Hello there."},
            report={
                "subscores": {
                    "pace": pace,
                    "clarity": clarity,
                    "energy": energy,
                },
                "explanation": [],
                "tips": [],
                "model_version": "model-a-v1",
            },
            error="",
        )

    def test_dashboard_stats_empty(self):
        response = self.client.get("/api/dashboard/stats")

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            response.json(),
            {
                "total_sessions": 0,
                "average_score": None,
                "best_score": None,
                "subscore_averages": {},
            },
        )

    def test_dashboard_stats_with_only_failed_sessions(self):
        Session.objects.create(
            user=self.user,
            status="failed",
            error="Failed.",
        )

        response = self.client.get("/api/dashboard/stats")

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            response.json(),
            {
                "total_sessions": 1,
                "average_score": None,
                "best_score": None,
                "subscore_averages": {},
            },
        )

    def test_dashboard_stats_with_data_and_other_user_isolation(self):
        self.make_done(
            self.user,
            78.4,
            80.0,
            70.0,
            90.0,
        )

        self.make_done(
            self.user,
            75.0,
            85.0,
            70.0,
            80.0,
        )

        self.make_done(
            self.user,
            72.2,
            90.0,
            70.0,
            80.0,
        )

        Session.objects.create(
            user=self.user,
            status="failed",
            error="Failed.",
        )

        self.make_done(
            self.other_user,
            100.0,
            100.0,
            100.0,
            100.0,
        )

        response = self.client.get("/api/dashboard/stats")

        self.assertEqual(response.status_code, 200)

        body = response.json()

        self.assertEqual(body["total_sessions"], 4)
        self.assertEqual(body["average_score"], 75.2)
        self.assertEqual(body["best_score"], 78.4)

        self.assertEqual(
            body["subscore_averages"],
            {
                "pace": 85.0,
                "clarity": 70.0,
                "energy": 83.3,
            },
        )

        # The other user only sees their own session.
        self.auth(self.other_token)

        other_body = self.client.get(
            "/api/dashboard/stats"
        ).json()

        self.assertEqual(other_body["total_sessions"], 1)
        self.assertEqual(other_body["average_score"], 100.0)
        self.assertEqual(other_body["best_score"], 100.0)

        self.assertEqual(
            other_body["subscore_averages"],
            {
                "pace": 100.0,
                "clarity": 100.0,
                "energy": 100.0,
            },
        )


class AdminAndErrorTests(BaseApiTestCase):

    def test_session_is_registered_in_admin_with_useful_columns(self):
        self.assertIn(Session, admin.site._registry)

        model_admin = admin.site._registry[Session]

        for column in (
            "id",
            "user",
            "status",
            "overall_score",
            "created_at",
        ):
            self.assertIn(column, model_admin.list_display)

    def test_unreadable_json_error_is_not_a_traceback(self):
        user, token = self.make_user("err@example.com")

        self.auth(token)

        response = self.client.post(
            "/api/sessions",
            data="not json",
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(set(response.json().keys()), {"detail"})
