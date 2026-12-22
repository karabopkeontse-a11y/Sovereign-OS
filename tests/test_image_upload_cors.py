"""Browser preflight coverage for workspace image uploads."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from sovereign_core.api import create_app


class WorkspaceImageUploadCorsTests(unittest.TestCase):
    def test_image_upload_preflight_allows_required_custom_filename_header(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {
                "SOVEREIGN_API_CORS_ORIGINS": "http://127.0.0.1:5173"
            }):
                app = create_app(Path(directory) / "sovereign.sqlite3", token="test-token")
                with TestClient(app) as client:
                    response = client.options(
                        "/api/v1/workspaces/workspace-a/images",
                        headers={
                            "Origin": "http://127.0.0.1:5173",
                            "Access-Control-Request-Method": "POST",
                            "Access-Control-Request-Headers": (
                                "authorization, content-type, x-file-name"
                            ),
                        },
                    )
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(
                response.headers.get("access-control-allow-origin"),
                "http://127.0.0.1:5173",
            )
            allowed = response.headers.get("access-control-allow-headers", "").lower()
            self.assertIn("x-file-name", allowed)
            self.assertIn("authorization", allowed)
            self.assertIn("content-type", allowed)


    def test_workspace_edit_and_permission_preflight_allow_put(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {
                "SOVEREIGN_API_CORS_ORIGINS": "http://127.0.0.1:5173"
            }):
                app = create_app(Path(directory) / "sovereign.sqlite3", token="test-token")
                with TestClient(app) as client:
                    response = client.options(
                        "/api/v1/workspaces/workspace-a",
                        headers={
                            "Origin": "http://127.0.0.1:5173",
                            "Access-Control-Request-Method": "PUT",
                            "Access-Control-Request-Headers": "authorization, content-type",
                        },
                    )
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(
                response.headers.get("access-control-allow-origin"),
                "http://127.0.0.1:5173",
            )
            allowed_methods = response.headers.get("access-control-allow-methods", "")
            self.assertIn("PUT", allowed_methods)
            allowed_headers = response.headers.get("access-control-allow-headers", "").lower()
            self.assertIn("authorization", allowed_headers)
            self.assertIn("content-type", allowed_headers)


if __name__ == "__main__":
    unittest.main()
