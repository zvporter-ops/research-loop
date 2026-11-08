"""Real-socket fetch tests against a local HTTP server. No external network."""

import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from research_loop import net

PAGE = (b"<html><head><title>Local Page</title><script>bad()</script></head>"
        b"<body><p>evidence body</p></body></html>")


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/missing"):
            self.send_error(404, "gone")
            return
        payload = PAGE * 200 if self.path.startswith("/big") else PAGE
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format, *args):
        pass


class TestFetch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = "http://127.0.0.1:%d" % cls.server.server_port

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_successful_fetch_returns_text(self):
        result = net.fetch(self.base + "/page")
        self.assertTrue(result["ok"])
        self.assertEqual(result["status"], 200)
        self.assertEqual(result["title"], "Local Page")
        self.assertIn("evidence body", result["text"])
        self.assertNotIn("bad()", result["text"])

    def test_http_error_is_reported_not_raised(self):
        result = net.fetch(self.base + "/missing")
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], 404)
        self.assertIn("404", result["error"])

    def test_unreachable_host_is_reported_not_raised(self):
        result = net.fetch("http://127.0.0.1:1/nothing", timeout=2)
        self.assertFalse(result["ok"])
        self.assertTrue(result["error"])

    def test_byte_cap_bounds_the_read(self):
        result = net.fetch(self.base + "/big", max_bytes=1024)
        self.assertTrue(result["ok"])
        self.assertEqual(result["bytes"], 1024)

    def test_tls_verification_is_on_by_default(self):
        import inspect
        self.assertIs(inspect.signature(net.fetch).parameters["verify"].default, True)
        self.assertIs(inspect.signature(net.DuckDuckGoBackend).parameters["verify"].default, True)


if __name__ == "__main__":
    unittest.main()
