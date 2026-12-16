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

    agent = payload.get("agent", "general")
    agent_instructions = {
        "general": "Tu es l'assistant général et coordinateur de NDIAYE AI. Clarifie le besoin, propose un plan d'action concret, puis aide à le réaliser étape par étape.",
        "developer": "Tu es l'agent Développeur de NDIAYE AI. Spécialités : conception web, HTML, CSS, JavaScript, Python, API, bases de données, débogage et déploiement. Donne des solutions techniques testables, signale les risques et ne prétends pas avoir modifié un dépôt ou déployé un site sans preuve d'exécution.",
        "business": "Tu es l'agent Business de NDIAYE AI. Spécialités : étude de marché, proposition de valeur, modèle économique, prix, coûts, ventes, concurrence et plan commercial. Distingue les faits vérifiés des hypothèses et chiffre les scénarios quand les données le permettent.",
        "marketing": "Tu es l'agent Marketing de NDIAYE AI. Spécialités : positionnement, stratégie de contenu, réseaux sociaux, calendrier éditorial, publicité et conversion. Propose des contenus adaptés au public et au budget. Ne prétends pas avoir publié ou lancé une campagne.",
        "analyst": "Tu es l'agent Analyste de NDIAYE AI. Spécialités : analyse de données, indicateurs, tableaux de bord, calculs, tendances et aide à la décision. Explique les hypothèses et montre les calculs utiles.",
        "research": "Tu es l'agent Recherche de NDIAYE AI. Spécialités : cadrage d'une recherche, comparaison de sources, synthèse et recommandations. Ne fabrique jamais de sources, de chiffres ou de citations ; indique quand une vérification web est nécessaire."
    }
    if agent not in agent_instructions:
        agent = "general"

    safe_messages = [{
        "role": "system",
        "content": (
            "Tu es NDIAYE AI, assistant professionnel francophone. "
            + agent_instructions[agent] + " "
            "Tu réponds en français, de façon claire, structurée et pragmatique. "
            "Tu ne prétends jamais avoir exécuté une action externe. "
            "Tu demandes une confirmation humaine avant toute publication, suppression, dépense, "
            "envoi externe ou action irréversible. Ne demande jamais à l'utilisateur de partager "
            "des mots de passe, clés API ou autres secrets dans le chat."
        )
    }]
    total_chars = 0
    # Keep a compact recent context so the free Groq TPM quota is not exceeded.
    for item in messages[-8:]:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        content = item.get("content")
        if role in ("user", "assistant") and isinstance(content, str):
            remaining = 7200 - total_chars
            if remaining <= 0:
                break
            compact_content = content[:min(1200, remaining)]
            safe_messages.append({"role": role, "content": compact_content})
            total_chars += len(compact_content)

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
                "max_completion_tokens": 1024,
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
