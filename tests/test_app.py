import sys
from pathlib import Path

import pytest

# Ensure the repository root is importable in GitHub Actions and local runs.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app as app_module


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(app_module, "admin_user", lambda: None)
    app_module.app.config.update(TESTING=True)
    with app_module.app.test_client() as test_client:
        yield test_client


def test_root_reports_api_identity(client):
    response = client.get("/")
    assert response.status_code == 200
    assert response.get_json()["service"] == "NDIAYE AI API"


def test_health_endpoint_exposes_limits(client):
    response = client.get("/healthz")
    data = response.get_json()
    assert response.status_code == 200
    assert data["status"] == "ok"
    assert data["max_request_bytes"] == 1024 * 1024
    assert data["rate_limit"] is True


def test_chat_rejects_missing_admin_session(client):
    response = client.post("/api/chat", json={"messages": [{"role": "user", "content": "Bonjour"}]})
    assert response.status_code == 401


def test_agent_lab_rejects_missing_admin_session(client):
    response = client.post("/api/agents/test", json={"agent": "developer"})
    assert response.status_code == 401


def test_unknown_agent_is_rejected_after_auth(monkeypatch):
    monkeypatch.setattr(app_module, "admin_user", lambda: {"id": "admin"})
    app_module.app.config.update(TESTING=True)
    with app_module.app.test_client() as test_client:
        response = test_client.post("/api/agents/test", json={"agent": "not-a-real-agent"})
    assert response.status_code == 400
    assert "Agent inconnu" in response.get_json()["error"]


def test_oversized_request_is_rejected_with_json_413(client):
    response = client.post("/api/chat", data=b"x" * (1024 * 1024 + 1), content_type="application/json")
    assert response.status_code == 413
    assert response.is_json
    assert "trop volumineuse" in response.get_json()["error"]


def test_api_cors_allows_the_published_frontend(client):
    response = client.options("/api/chat", headers={"Origin": "https://ameth9ndiaye535-a11y.github.io", "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "authorization,content-type"})
    assert response.status_code in (200, 204)
    assert response.headers.get("Access-Control-Allow-Origin") == "https://ameth9ndiaye535-a11y.github.io"


def test_api_cors_rejects_untrusted_origin(client):
    response = client.options("/api/chat", headers={"Origin": "https://example.invalid", "Access-Control-Request-Method": "POST"})
    assert response.headers.get("Access-Control-Allow-Origin") != "https://example.invalid"



def test_website_generation_rejects_missing_admin_session(client):
    response = client.post("/api/agents/generate-website", json={})
    assert response.status_code == 401


def test_commit_proposal_rejects_missing_admin_session(client):
    response = client.post("/api/agents/commit-proposal", json={})
    assert response.status_code == 401


def test_open_draft_pr_rejects_missing_admin_session(client):
    response = client.post("/api/agents/open-draft-pr", json={})
    assert response.status_code == 401


def test_website_generation_validates_task_before_external_calls(monkeypatch):
    monkeypatch.setattr(app_module, "admin_user", lambda: {"id": "admin"})
    monkeypatch.setattr(app_module, "github_headers", lambda: {"Authorization": "Bearer test"})
    monkeypatch.setattr(app_module, "github_repo_accessible", lambda headers, repository: {"default_branch": "main"})
    app_module.app.config.update(TESTING=True)
    with app_module.app.test_client() as test_client:
        response = test_client.post(
            "/api/agents/generate-website",
            json={"task": "", "repository": "owner/repo"},
        )
    assert response.status_code == 400
    assert "mission" in response.get_json()["error"].lower()


def test_commit_proposal_rejects_incomplete_file_set_after_auth(monkeypatch):
    monkeypatch.setattr(app_module, "admin_user", lambda: {"id": "admin"})
    app_module.app.config.update(TESTING=True)
    with app_module.app.test_client() as test_client:
        response = test_client.post(
            "/api/agents/commit-proposal",
            json={
                "repository": "owner/repo",
                "base_branch": "main",
                "files": [{"path": "index.html", "content": "<html><body>ok</body></html>"}],
            },
        )
    assert response.status_code == 400
    assert "exactement trois fichiers" in response.get_json()["error"]


def test_website_structural_validator_accepts_coherent_files():
    report = app_module.validate_website_files({
        "index.html": '<!DOCTYPE html><html><head><link rel="stylesheet" href="style.css"><script src="app.js" defer></script></head><body><main id="main"></main></body></html>',
        "style.css": "body { margin: 0; }\n@media (max-width: 600px) { body { margin: 8px; } }",
        "app.js": 'document.querySelector("#main"); window.addEventListener("load", function () {});',
    })
    assert report["passed"] is True
    assert report["blocking"] == []


def test_website_structural_validator_rejects_broken_assets_and_ids():
    report = app_module.validate_website_files({
        "index.html": '<!DOCTYPE html><html><head></head><body><main id="main"></main><a href="#missing">Lien</a></body></html>',
        "style.css": "body { color: black; }",
        "app.js": 'document.querySelector("#absent");',
    })
    assert report["passed"] is False
    assert "index.html ne charge pas style.css." in report["blocking"]
    assert "Lien interne cassé vers #missing." in report["major"]
    assert "app.js référence l'identifiant absent #absent." in report["major"]


def test_orchestration_rejects_missing_admin_session(client, monkeypatch):
    monkeypatch.setattr(app_module.limiter, "enabled", False)
    response = client.post("/api/agents/orchestrate", json={"mission": "Créer un site"})
    assert response.status_code == 401


def test_orchestration_rejects_invalid_n8n_service_token(client, monkeypatch):
    monkeypatch.setattr(app_module.limiter, "enabled", False)
    monkeypatch.setattr(app_module, "admin_user", lambda: None)
    monkeypatch.setenv("N8N_WEBHOOK_SECRET", "expected-secret")
    response = client.post(
        "/api/agents/orchestrate",
        json={"mission": "Créer un site"},
        headers={"X-NDIAYE-N8N-TOKEN": "wrong-secret"},
    )
    assert response.status_code == 401


def test_orchestration_accepts_n8n_service_token(monkeypatch):
    monkeypatch.setattr(app_module.limiter, "enabled", False)
    monkeypatch.setattr(app_module, "admin_user", lambda: None)
    monkeypatch.setenv("N8N_WEBHOOK_SECRET", "expected-secret")
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    responses = iter([
        '{"objective":"Créer le site","tasks":[{"role":"frontend","task":"Construire la page"},{"role":"security","task":"Vérifier les accès"}],"acceptance_criteria":["Page complète","Accès protégés"]}',
        "Livrable frontend prêt pour revue.",
        "Contrôles de sécurité à appliquer.",
        '{"verdict":"PASS","blocking_issues":[],"major_issues":[],"minor_issues":[]}',
    ])
    monkeypatch.setattr(app_module, "_orchestration_call", lambda *args, **kwargs: next(responses))
    app_module.app.config.update(TESTING=True)
    with app_module.app.test_client() as test_client:
        response = test_client.post(
            "/api/agents/orchestrate",
            json={"mission": "Créer un site sécurisé"},
            headers={"X-NDIAYE-N8N-TOKEN": "expected-secret"},
        )
    assert response.status_code == 200
    assert response.get_json()["status"] == "ready_for_human_review"


def test_orchestration_validates_mission_before_calling_groq(monkeypatch):
    monkeypatch.setattr(app_module.limiter, "enabled", False)
    monkeypatch.setattr(app_module, "admin_user", lambda: {"id": "admin"})
    monkeypatch.setattr(app_module, "_orchestration_call", lambda *args, **kwargs: pytest.fail("Groq ne doit pas être appelé"))
    app_module.app.config.update(TESTING=True)
    with app_module.app.test_client() as test_client:
        response = test_client.post("/api/agents/orchestrate", json={"mission": ""})
    assert response.status_code == 400
    assert "mission" in response.get_json()["error"].lower()


def test_orchestration_json_parser_rejects_non_object():
    assert app_module._orchestration_json('["not", "an", "object"]') is None
    assert app_module._orchestration_json("not json") is None


def test_orchestration_defines_named_team_roles_with_honest_capability_limits():
    roles = app_module.ORCHESTRATION_ROLES
    assert "prince" in roles and "PRINCE" in roles["prince"]
    assert "RECHERCHE WEB NON EXÉCUTÉE" in roles["prince"]
    assert "mbaye" in roles and "MBAYE" in roles["mbaye"]
    assert "sans prétendre avoir modifié le dépôt" in roles["mbaye"]
    assert "bamba" in roles and "BAMBA" in roles["bamba"]
    assert "NON TESTÉS" in roles["bamba"]


def test_orchestration_returns_human_review_only_after_qa_pass(monkeypatch):
    monkeypatch.setattr(app_module.limiter, "enabled", False)
    monkeypatch.setattr(app_module, "admin_user", lambda: {"id": "admin"})
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    responses = iter([
        '{"objective":"Créer le site","tasks":[{"role":"frontend","task":"Construire la page"},{"role":"security","task":"Vérifier les accès"}],"acceptance_criteria":["Page complète","Accès protégés"]}',
        "Livrable frontend prêt pour revue.",
        "Contrôles de sécurité à appliquer.",
        '{"verdict":"PASS","blocking_issues":[],"major_issues":[],"minor_issues":[]}',
    ])
    monkeypatch.setattr(app_module, "_orchestration_call", lambda *args, **kwargs: next(responses))
    app_module.app.config.update(TESTING=True)
    with app_module.app.test_client() as test_client:
        response = test_client.post("/api/agents/orchestrate", json={"mission": "Créer un site sécurisé"})
    data = response.get_json()
    assert response.status_code == 200
    assert data["approved"] is True
    assert data["status"] == "ready_for_human_review"
    assert data["history"][-1]["stage"] == "coo_final_gate"


def test_orchestration_blocks_delivery_when_qa_recheck_fails(monkeypatch):
    monkeypatch.setattr(app_module.limiter, "enabled", False)
    monkeypatch.setattr(app_module, "admin_user", lambda: {"id": "admin"})
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    responses = iter([
        '{"objective":"Créer le site","tasks":[{"role":"frontend","task":"Construire la page"},{"role":"backend","task":"Créer API"}],"acceptance_criteria":["Fonctionnel"]}',
        "Page proposée.",
        "API proposée.",
        '{"verdict":"REWORK","blocking_issues":["Le formulaire ne fonctionne pas"],"major_issues":[],"minor_issues":[]}',
        '{"summary":"Livrables corrigés","corrected_deliverables":[{"role":"frontend","deliverable":"Page corrigée avec formulaire accessible et validation robuste."},{"role":"backend","deliverable":"API corrigée avec validation et traitement sûr du formulaire."}],"unresolved_issues":[]}',
        '{"verdict":"REWORK","blocking_issues":["Le formulaire reste non vérifié"],"major_issues":[],"minor_issues":[]}',
    ])
    monkeypatch.setattr(app_module, "_orchestration_call", lambda *args, **kwargs: next(responses))
    app_module.app.config.update(TESTING=True)
    with app_module.app.test_client() as test_client:
        response = test_client.post("/api/agents/orchestrate", json={"mission": "Créer un site avec formulaire"})
    data = response.get_json()
    assert response.status_code == 200
    assert data["approved"] is False
    assert data["status"] == "blocked_by_qa"
    assert data["qa"]["verdict"] == "REWORK"


def test_execution_first_policy_is_central_and_evidence_based():
    policy = app_module.EXECUTION_FIRST_POLICY
    assert "EXÉCUTION AVANT CONSEIL" in policy
    assert "capacités réellement disponibles" in policy
    assert "preuve observable" in policy
    assert "ne simule pas" in policy
    assert "approbation humaine" in policy


def test_agent_capabilities_requires_admin(monkeypatch):
    monkeypatch.setattr(app_module, "admin_user", lambda: None)
    app_module.app.config.update(TESTING=True)
    with app_module.app.test_client() as test_client:
        response = test_client.get("/api/agents/capabilities")
    assert response.status_code == 401


def test_agent_capabilities_lists_real_tool_surfaces(monkeypatch):
    monkeypatch.setattr(app_module, "admin_user", lambda: {"id": "admin"})
    app_module.app.config.update(TESTING=True)
    with app_module.app.test_client() as test_client:
        response = test_client.get("/api/agents/capabilities")
    data = response.get_json()
    assert response.status_code == 200
    assert "coo" in data["capabilities"]
    assert "github" in data["capabilities"]
    assert "integrations" in data["capabilities"]
    assert "persistence" in data


def test_sensitive_approval_requires_code_and_is_verified(monkeypatch):
    monkeypatch.setattr(app_module, "admin_user", lambda: {"id": "admin"})
    app_module.app.config.update(TESTING=True)
    with app_module.app.test_client() as test_client:
        requested = test_client.post("/api/agents/request-approval", json={
            "action": "merge_pr",
            "repository": "owner/repo",
            "details": {"pull_number": 42},
        })
        data = requested.get_json()
        wrong = test_client.post("/api/agents/approve-action", json={
            "approval_id": data["approval_id"],
            "approval_code": "wrong",
        })
        approved = test_client.post("/api/agents/approve-action", json={
            "approval_id": data["approval_id"],
            "approval_code": data["approval_code"],
        })
    assert requested.status_code == 200
    assert wrong.status_code == 403
    assert approved.status_code == 200
    assert approved.get_json()["status"] == "approved"


def test_merge_requires_human_approval(monkeypatch):
    monkeypatch.setattr(app_module, "admin_user", lambda: {"id": "admin"})
    app_module.app.config.update(TESTING=True)
    with app_module.app.test_client() as test_client:
        response = test_client.post("/api/agents/merge-draft-pr", json={
            "repository": "owner/repo",
            "pull_number": 42,
            "approval_id": "missing",
            "approval_code": "missing",
        })
    assert response.status_code == 403
    assert "approbation humaine" in response.get_json()["error"]


def test_merge_executes_only_after_matching_approval(monkeypatch):
    monkeypatch.setattr(app_module, "admin_user", lambda: {"id": "admin"})
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")

    approval_id = "test-approval"
    approval_code = "test-code"
    app_module.APPROVAL_STORE[approval_id] = {
        "id": approval_id,
        "code": approval_code,
        "action": "merge_pr",
        "repository": "owner/repo",
        "details": {"pull_number": 42},
        "status": "approved",
        "created_at": "2026-12-28T14:00:00Z",
        "approved_at": "2026-12-28T14:01:00Z",
    }

    class FakeResponse:
        status_code = 200
        content = b'{"merged":true,"sha":"abc123"}'

        @staticmethod
        def json():
            return {"merged": True, "sha": "abc123"}

    captured = {}
    def fake_put(url, **kwargs):
        captured["url"] = url
        captured["json"] = kwargs["json"]
        return FakeResponse()

    monkeypatch.setattr(app_module.requests, "put", fake_put)
    app_module.app.config.update(TESTING=True)
    with app_module.app.test_client() as test_client:
        response = test_client.post("/api/agents/merge-draft-pr", json={
            "repository": "owner/repo",
            "pull_number": 42,
            "approval_id": approval_id,
            "approval_code": approval_code,
        })
    assert response.status_code == 200
    assert response.get_json()["status"] == "merged"
    assert captured["url"].endswith("/pulls/42/merge")
    assert captured["json"]["merge_method"] == "squash"



def test_integrations_status_requires_admin(client):
    response = client.get("/api/integrations/status")
    assert response.status_code == 401


def test_integrations_status_checks_supabase_and_reports_missing_render_key(monkeypatch):
    monkeypatch.setattr(app_module, "admin_user", lambda: {"id": "admin"})
    monkeypatch.delenv("RENDER_API_KEY", raising=False)

    class FakeResponse:
        status_code = 200

    calls = []
    def fake_get(url, **kwargs):
        calls.append(url)
        assert "Authorization" in kwargs["headers"]
        return FakeResponse()

    monkeypatch.setattr(app_module.requests, "get", fake_get)
    app_module.app.config.update(TESTING=True)
    with app_module.app.test_client() as test_client:
        response = test_client.get("/api/integrations/status", headers={"Authorization": "Bearer test-session"})
    data = response.get_json()
    assert response.status_code == 200
    assert data["supabase"]["connected"] is True
    assert data["supabase"]["database"] is True
    assert data["render"]["configured"] is False
    assert data["render"]["connected"] is False
    assert len(calls) == 1


def test_integrations_status_verifies_render_api_key_without_exposing_it(monkeypatch):
    monkeypatch.setattr(app_module, "admin_user", lambda: {"id": "admin"})
    monkeypatch.setenv("RENDER_API_KEY", "render-test-secret")

    class FakeResponse:
        status_code = 200

    calls = []
    def fake_get(url, **kwargs):
        calls.append((url, kwargs))
        return FakeResponse()

    monkeypatch.setattr(app_module.requests, "get", fake_get)
    app_module.app.config.update(TESTING=True)
    with app_module.app.test_client() as test_client:
        response = test_client.get("/api/integrations/status", headers={"Authorization": "Bearer test-session"})
    data = response.get_json()
    assert response.status_code == 200
    assert data["render"]["connected"] is True
    assert "render-test-secret" not in response.get_data(as_text=True)
    assert calls[-1][1]["headers"]["Authorization"] == "Bearer render-test-secret"


def test_github_status_requires_admin(client):
    response = client.get("/api/github/status")
    assert response.status_code == 401


def test_github_status_checks_real_token_authentication(monkeypatch):
    monkeypatch.setattr(app_module, "admin_user", lambda: {"id": "admin"})
    monkeypatch.setenv("GITHUB_TOKEN", "github-test-secret")

    class FakeResponse:
        status_code = 200
        content = b'{"login":"ndiaye-test"}'
        headers = {"X-OAuth-Scopes": "repo"}

        @staticmethod
        def json():
            return {"login": "ndiaye-test"}

    calls = []
    def fake_get(url, **kwargs):
        calls.append((url, kwargs))
        return FakeResponse()

    monkeypatch.setattr(app_module.requests, "get", fake_get)
    app_module.app.config.update(TESTING=True)
    with app_module.app.test_client() as test_client:
        response = test_client.get("/api/github/status")
    data = response.get_json()
    assert response.status_code == 200
    assert data["connected"] is True
    assert data["login"] == "ndiaye-test"
    assert data["mode"] == "authenticated"
    assert "github-test-secret" not in response.get_data(as_text=True)
    assert calls[0][0].endswith("/user")


def test_github_status_rejects_invalid_token(monkeypatch):
    monkeypatch.setattr(app_module, "admin_user", lambda: {"id": "admin"})
    monkeypatch.setenv("GITHUB_TOKEN", "invalid")

    class FakeResponse:
        status_code = 401
        content = b'{"message":"Bad credentials"}'
        headers = {}

    monkeypatch.setattr(app_module.requests, "get", lambda *args, **kwargs: FakeResponse())
    app_module.app.config.update(TESTING=True)
    with app_module.app.test_client() as test_client:
        response = test_client.get("/api/github/status")
    assert response.status_code == 502
    assert response.get_json()["connected"] is False


def test_orchestration_call_disables_tools_and_enables_json_mode(monkeypatch):
    captured = {}

    class FakeResponse:
        status_code = 200
        @staticmethod
        def json():
            return {"choices": [{"message": {"content": '{"ok":true}'}, "finish_reason": "stop"}]}

    def fake_post(url, **kwargs):
        captured["url"] = url
        captured["body"] = kwargs["json"]
        return FakeResponse()

    monkeypatch.setattr(app_module.requests, "post", fake_post)
    result = app_module._orchestration_call(
        "test-key", "openai/gpt-oss-20b",
        "Tu es COO.", "Planifie la mission.", 300, json_mode=True
    )
    assert result == '{"ok":true}'
    assert captured["body"]["tool_choice"] == "none"
    assert captured["body"]["response_format"] == {"type": "json_object"}
    assert "MODE TEXTE UNIQUEMENT" in captured["body"]["messages"][0]["content"]


def test_orchestration_call_uses_text_only_mode_for_specialists(monkeypatch):
    captured = {}

    class FakeResponse:
        status_code = 200
        @staticmethod
        def json():
            return {"choices": [{"message": {"content": "Livrable concret."}, "finish_reason": "stop"}]}

    def fake_post(url, **kwargs):
        captured["body"] = kwargs["json"]
        return FakeResponse()

    monkeypatch.setattr(app_module.requests, "post", fake_post)
    result = app_module._orchestration_call(
        "test-key", "openai/gpt-oss-20b", "Tu es développeur.",
        "Réalise le travail.", 300
    )
    assert result == "Livrable concret."
    assert captured["body"]["tool_choice"] == "none"
    assert "response_format" not in captured["body"]
