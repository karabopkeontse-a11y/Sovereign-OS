"""Network-boundary tests for the read-only public page reader."""
import unittest
from unittest.mock import patch

from sovereign_core.safe_web_reader import _validated_target, fetch_public_page_text


class SafeWebReaderBoundaryTests(unittest.TestCase):
    def test_rejects_local_private_reserved_and_credential_urls(self):
        for url in (
            "http://127.0.0.1/",
            "http://10.0.0.2/",
            "http://[::1]/",
            "https://user:secret@example.com/",
            "https://example.com:8443/",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                _validated_target(url)

    def test_rejects_hostname_if_any_dns_answer_is_not_public(self):
        answers = [
            (2, 1, 6, "", ("93.184.216.34", 443)),
            (2, 1, 6, "", ("192.168.1.5", 443)),
        ]
        with patch("sovereign_core.safe_web_reader.socket.getaddrinfo", return_value=answers):
            with self.assertRaisesRegex(ValueError, "Private"):
                _validated_target("https://example.com/")

    def test_https_redirect_cannot_downgrade_to_http(self):
        class Response:
            status = 302
            def getheader(self, name):
                return "http://example.org/landing" if name == "Location" else None
        connection = type("Connection", (), {"close": lambda self: None})()
        urlsplit = __import__("urllib.parse", fromlist=["urlsplit"]).urlsplit
        with patch("sovereign_core.safe_web_reader._validated_target", side_effect=[
            (urlsplit("https://example.com/"), "example.com", 443, ["93.184.216.34"], "/"),
            (urlsplit("http://example.org/landing"), "example.org", 80, ["93.184.216.35"], "/landing"),
        ]), patch("sovereign_core.safe_web_reader._request", return_value=(connection, Response())) as request:
            with self.assertRaisesRegex(ValueError, "HTTPS-to-HTTP"):
                fetch_public_page_text("https://example.com/")
        request.assert_called_once()

    def test_redirect_target_is_revalidated_before_any_second_connection(self):
        import socket
        public = [(2, 1, 6, "", ("93.184.216.34", 443))]
        private = [(2, 1, 6, "", ("127.0.0.1", 443))]
        with patch("sovereign_core.safe_web_reader.socket.getaddrinfo", side_effect=[public, private]), \\
             patch("sovereign_core.safe_web_reader._request") as request:
            request.return_value = (
                type("Connection", (), {"close": lambda self: None})(),
                type("Response", (), {
                    "status": 302,
                    "getheader": lambda self, name: "https://internal.example/admin" if name == "Location" else None,
                })(),
            )
            with self.assertRaisesRegex(ValueError, "Private"):
                fetch_public_page_text("https://public.example/")
        request.assert_called_once()

    def test_resolves_and_pins_only_public_destination(self):
        answers = [(2, 1, 6, "", ("93.184.216.34", 443))]
        with patch("sovereign_core.safe_web_reader.socket.getaddrinfo", return_value=answers):
            parsed, host, port, addresses, path = _validated_target("https://example.com/a?q=1")
        self.assertEqual(host, "example.com")
        self.assertEqual(port, 443)
        self.assertEqual(addresses, ["93.184.216.34"])
        self.assertEqual(path, "/a?q=1")


if __name__ == "__main__":
    unittest.main()
