import os
from flask import Flask, jsonify, request
from flask_cors import CORS
import requests

app = Flask(__name__)
allowed_origins = [
    "https://ameth9ndiaye535-a11y.github.io",
    "http://localhost:5500",
    "http://127.0.0.1:5500",
]
CORS(app, resources={r"/api/*": {"origins": allowed_origins}})

GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"

@app.get("/healthz")
def healthz():
    return jsonify({"status": "ok", "service": "NDIAYE AI API"})

@app.post("/api/chat")
def chat():
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        return jsonify({
            "error": "Le moteur IA gratuit n'est pas encore configuré.",
            "setup": "Ajoutez GROQ_API_KEY dans les variables d'environnement du service Render."
        }), 503

    payload = request.get_json(silent=True) or {}
    messages = payload.get("messages", [])
    if not isinstance(messages, list) or not messages:
        return jsonify({"error": "Le message est vide ou invalide."}), 400

    safe_messages = [{
        "role": "system",
        "content": (
            "Tu es NDIAYE AI, assistant professionnel francophone. "
            "Tu aides à planifier et préparer des missions. "
            "Tu ne prétends jamais avoir exécuté une action externe. "
            "Tu demandes une confirmation humaine avant toute publication, suppression, dépense, "
            "envoi externe ou action irréversible. Sois clair, précis et pragmatique."
        )
    }]
    for item in messages[-12:]:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        content = item.get("content")
        if role in ("user", "assistant") and isinstance(content, str):
            safe_messages.append({"role": role, "content": content[:8000]})

    try:
        response = requests.post(
            GROQ_CHAT_URL,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": os.getenv("GROQ_MODEL", "openai/gpt-oss-20b"),
                "messages": safe_messages,
                "temperature": 0.4,
                "max_completion_tokens": 2048,
            },
            timeout=60,
        )
        try:
            data = response.json()
        except ValueError:
            data = {}

        if response.status_code >= 400:
            provider_error = data.get("error", {})
            message = provider_error.get("message") if isinstance(provider_error, dict) else None
            app.logger.warning("Groq API returned HTTP %s: %s", response.status_code, message or "provider error")
            return jsonify({
                "error": message or "Le fournisseur IA a refusé la demande. Vérifie la clé Groq et les limites du compte."
            }), 502

        answer = data["choices"][0]["message"]["content"]
        if not isinstance(answer, str) or not answer.strip():
            return jsonify({"error": "Le moteur IA a renvoyé une réponse vide. Réessaie."}), 502
        return jsonify({"reply": answer})
    except requests.Timeout:
        return jsonify({"error": "Le moteur IA met trop de temps à répondre. Réessaie."}), 504
    except Exception:
        app.logger.exception("Groq provider request failed")
        return jsonify({"error": "Impossible de joindre le moteur IA pour le moment."}), 502

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "10000")))
