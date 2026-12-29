import json
import unittest
import urllib.error
import urllib.request

SITE = "https://ameth9ndiaye535-a11y.github.io/ndiaye-ai"
API = "https://ndiaye-ai-api.onrender.com"


def request(url, method="GET", body=None, headers=None):
    data = None if body is None else json.dumps(body).encode("utf-8")
    request_headers = {"User-Agent": "NDIAYE-AI-live-tests/1.0"}
    if data is not None:
        request_headers["Content-Type"] = "application/json"
    request_headers.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=request_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=35) as response:
            return response.status, response.headers, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.headers, error.read()


class NDIAYEAILiveTests(unittest.TestCase):
    # 18 live checks; no login, paid API call, write, or user data is used.

    def test_01_site_homepage_returns_200(self):
        status, _, _ = request(SITE + "/")
        self.assertEqual(status, 200)

    def test_02_site_contains_ndiaye_ai(self):
        _, _, body = request(SITE + "/")
        self.assertIn(b"NDIAYE", body.upper())

    def test_03_stylesheet_returns_200(self):
        status, _, _ = request(SITE + "/style.css")
        self.assertEqual(status, 200)

    def test_04_stylesheet_supports_reduced_motion(self):
        _, _, body = request(SITE + "/style.css")
        self.assertIn(b"prefers-reduced-motion", body)

    def test_05_javascript_returns_200(self):
        status, _, _ = request(SITE + "/app.js")
        self.assertEqual(status, 200)

    def test_06_public_signup_is_disabled_in_frontend(self):
        _, _, body = request(SITE + "/app.js")
        self.assertNotIn(b'authRequest("signup"', body)
        self.assertNotIn(b"signupMode", body)

    def test_07_api_root_returns_200(self):
        status, _, _ = request(API + "/")
        self.assertEqual(status, 200)

    def test_08_api_root_identifies_service(self):
        _, _, body = request(API + "/")
        payload = json.loads(body)
        self.assertEqual(payload.get("service"), "NDIAYE AI API")
        self.assertEqual(payload.get("status"), "ok")

    def test_09_health_endpoint_returns_200(self):
        status, _, _ = request(API + "/healthz")
        self.assertEqual(status, 200)

    def test_10_health_endpoint_returns_json_ok(self):
        _, _, body = request(API + "/healthz")
        self.assertEqual(json.loads(body).get("status"), "ok")
        self.assertTrue(json.loads(body).get("rate_limit"))
        self.assertEqual(json.loads(body).get("max_request_bytes"), 1024 * 1024)

    def test_11_cors_allows_the_github_pages_origin(self):
        status, headers, _ = request(
            API + "/api/chat",
            method="OPTIONS",
            headers={
                "Origin": "https://ameth9ndiaye535-a11y.github.io",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "authorization,content-type",
            },
        )
        self.assertIn(status, (200, 204))
        self.assertEqual(
            headers.get("Access-Control-Allow-Origin"),
            "https://ameth9ndiaye535-a11y.github.io",
        )

    def test_12_chat_requires_authentication(self):
        status, _, _ = request(API + "/api/chat", method="POST", body={"messages": []})
        self.assertEqual(status, 401)

    def test_13_oversized_api_request_returns_413(self):
        status, _, _ = request(
            API + "/api/chat",
            method="POST",
            body={"large": "x" * (1024 * 1024 + 10)},
        )
        self.assertEqual(status, 413)

    def test_14_github_status_requires_authentication(self):
        status, _, _ = request(API + "/api/github/status")
        self.assertEqual(status, 401)

    def test_15_commit_proposal_requires_authentication(self):
        status, _, _ = request(
            API + "/api/agents/commit-proposal",
            method="POST",
            body={},
        )
        self.assertEqual(status, 401)

    def test_16_mission_orchestration_requires_authentication(self):
        status, _, _ = request(
            API + "/api/agents/orchestrate",
            method="POST",
            body={"mission": "test"},
        )
        self.assertEqual(status, 401)

    def test_17_agent_capabilities_requires_authentication(self):
        status, _, _ = request(API + "/api/agents/capabilities")
        self.assertEqual(status, 401)

    def test_18_sensitive_merge_requires_authentication(self):
        status, _, _ = request(
            API + "/api/agents/merge-draft-pr",
            method="POST",
            body={
                "repository": "owner/repo",
                "pull_number": 1,
                "approval_id": "test",
                "approval_code": "test",
            },
        )
        self.assertEqual(status, 401)


if __name__ == "__main__":
    unittest.main(verbosity=2)
