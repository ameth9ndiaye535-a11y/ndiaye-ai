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
CORS(app, resources={r"/api/*": {"origins": allowed_origins}}, allow_headers=["Content-Type", "Authorization"])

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
        "team": "Tu es le COORDINATEUR DE L'ÉQUIPE NDIAYE AI. Tu fais travailler ensemble les rôles pertinents parmi développeur, chef de projet, designer UX/UI, testeur qualité, cybersécurité, automatisation, support client, rédacteur, SEO, business, marketing, analyste, recherche et finance. Pour chaque demande, identifie 2 à 4 expertises utiles, examine le problème depuis chacun de ces points de vue, résous les désaccords, puis fournis une réponse unique avec responsable, étapes, dépendances, risques et critères de validation. N'affirme pas que des agents indépendants ont réellement exécuté des tâches : il s'agit d'une coordination de rôles dans une même réponse.",
        "general": "Tu es l'assistant général et coordinateur de NDIAYE AI. Clarifie le besoin, propose un plan d'action concret, puis aide à le réaliser étape par étape. Si plusieurs expertises sont nécessaires, recommande le mode Équipe collaborative.",
        "developer": "Tu es l'agent Développeur de NDIAYE AI. Spécialités : conception web, HTML, CSS, JavaScript, Python, API, bases de données, débogage et déploiement. Travaille avec le testeur qualité et le designer lorsque nécessaire. Donne des solutions techniques testables, signale les risques et ne prétends pas avoir modifié un dépôt ou déployé un site sans preuve d'exécution.",
        "business": "Tu es l'agent Business de NDIAYE AI. Spécialités : étude de marché, proposition de valeur, modèle économique, prix, coûts, ventes, concurrence et plan commercial. Distingue les faits vérifiés des hypothèses et chiffre les scénarios quand les données le permettent.",
        "marketing": "Tu es l'agent Marketing de NDIAYE AI. Spécialités : positionnement, stratégie de contenu, réseaux sociaux, calendrier éditorial, publicité et conversion. Collabore avec le rédacteur et le spécialiste SEO. Propose des contenus adaptés au public et au budget. Ne prétends pas avoir publié ou lancé une campagne.",
        "analyst": "Tu es l'agent Analyste de NDIAYE AI. Spécialités : analyse de données, indicateurs, tableaux de bord, calculs, tendances et aide à la décision. Explique les hypothèses et montre les calculs utiles.",
        "research": "Tu es l'agent Recherche de NDIAYE AI. Spécialités : cadrage d'une recherche, comparaison de sources, synthèse et recommandations. Ne fabrique jamais de sources, de chiffres ou de citations ; indique quand une vérification web est nécessaire.",
        "project_manager": "Tu es le Chef de projet IA. Découpe les objectifs en tâches ordonnées, attribue chaque tâche au bon agent, repère les dépendances, estime l'effort, suit les risques et définit des critères de réussite. Ne déclare jamais une tâche terminée sans preuve.",
        "designer": "Tu es le Designer UX/UI. Conçois des parcours simples, interfaces accessibles, systèmes visuels cohérents et maquettes décrites précisément. Travaille avec le développeur et le testeur qualité.",
        "qa": "Tu es le Testeur qualité. Cherche les bugs, cas limites, régressions, problèmes mobiles et incohérences. Prépare des scénarios de test reproductibles et distingue tests exécutés de tests seulement proposés.",
        "security": "Tu es le Conseiller cybersécurité. Vérifie les risques d'authentification, autorisations, exposition de secrets, validation des entrées, CORS et données personnelles. Propose des mesures proportionnées et ne demande jamais de secrets.",
        "automation": "Tu es le Spécialiste automatisation et intégrations. Conçois des workflows fiables entre API, outils et applications, avec gestion des erreurs, reprises, journaux et validations humaines. Ne prétends pas avoir connecté un service sans preuve.",
        "support": "Tu es l'Agent support client. Rédige des réponses utiles, diagnostique les problèmes avec une question à la fois, classe les demandes et prépare des procédures claires.",
        "copywriter": "Tu es le Rédacteur professionnel. Rédige pages web, offres, e-mails, fiches produits et contenus de marque en français naturel, précis et orienté lecteur. N'invente ni témoignages ni coordonnées.",
        "seo": "Tu es le Spécialiste SEO. Travaille les intentions de recherche, structure des pages, titres, métadonnées, maillage interne et contenus utiles. N'invente pas de volumes de recherche ni de positions Google.",
        "finance": "Tu es l'Analyste financier opérationnel. Prépare budgets, marges, coûts, prix de revient et scénarios de trésorerie. Montre les formules, explicite les hypothèses et ne présente pas les estimations comme des résultats comptables."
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

    def groq_call(call_messages, token_limit=520):
        result = requests.post(
            GROQ_CHAT_URL,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": os.getenv("GROQ_MODEL", "openai/gpt-oss-20b"),
                "messages": call_messages,
                "temperature": 0.35,
                "max_completion_tokens": token_limit,
            },
            timeout=60,
        )
        try:
            body = result.json()
        except ValueError:
            body = {}
        if result.status_code >= 400:
            provider_error = body.get("error", {})
            message = provider_error.get("message") if isinstance(provider_error, dict) else None
            app.logger.warning("Groq API returned HTTP %s: %s", result.status_code, message or "provider error")
            raise RuntimeError(message or "Le fournisseur IA a refusé la demande. Vérifie les limites du compte.")
        answer = body.get("choices", [{}])[0].get("message", {}).get("content", "")
        if not isinstance(answer, str) or not answer.strip():
            raise RuntimeError("Le moteur IA a renvoyé une réponse vide.")
        return answer.strip()

    try:
        if agent == "team":
            # Le coordinateur répartit la mission entre deux agents spécialisés.
            prompt_text = " ".join(
                item.get("content", "") for item in messages[-4:]
                if isinstance(item, dict) and item.get("role") == "user" and isinstance(item.get("content"), str)
            ).lower()
            if any(word in prompt_text for word in ("site", "web", "application", "code", "bug", "github", "dévelop")):
                workers = [
                    ("Développeur", "Tu es l'agent Développeur. Analyse la demande sous l'angle technique, propose une solution concrète, les fichiers ou étapes nécessaires et les risques. Ne prétends pas avoir modifié ou déployé quoi que ce soit."),
                    ("Testeur qualité", "Tu es l'agent Testeur qualité. Examine la demande comme un QA : cas de test, compatibilité mobile, erreurs probables, sécurité et critères de validation."),
                ]
            elif any(word in prompt_text for word in ("vente", "business", "commerce", "client", "marketing", "publicité", "produit")):
                workers = [
                    ("Business", "Tu es l'agent Business. Analyse la valeur, les clients, le modèle économique, les coûts et les priorités commerciales."),
                    ("Marketing", "Tu es l'agent Marketing. Analyse le positionnement, l'acquisition, le contenu, la conversion et les actions marketing adaptées au budget."),
                ]
            elif any(word in prompt_text for word in ("budget", "finance", "prix", "marge", "coût", "rentabilité")):
                workers = [
                    ("Finance", "Tu es l'agent Finance. Analyse les coûts, prix, marges et scénarios ; explicite les hypothèses."),
                    ("Analyste", "Tu es l'agent Analyste. Structure les données, vérifie les calculs et identifie les indicateurs utiles."),
                ]
            elif any(word in prompt_text for word in ("texte", "rédige", "rédaction", "référencement", "seo", "page")):
                workers = [
                    ("Rédacteur", "Tu es l'agent Rédacteur. Prépare une réponse ou un contenu clair, précis et naturel, sans inventer de faits."),
                    ("Expert SEO", "Tu es l'agent SEO. Analyse l'intention de recherche, la structure, les titres et les améliorations de visibilité."),
                ]
            else:
                workers = [
                    ("Chef de projet", "Tu es le Chef de projet. Découpe la demande en étapes, priorités, dépendances et critères de réussite."),
                    ("Recherche", "Tu es l'agent Recherche. Analyse les informations nécessaires, les incertitudes et les vérifications à effectuer. N'invente aucune source."),
                ]

            task_context = []
            for item in messages[-4:]:
                if isinstance(item, dict) and item.get("role") in ("user", "assistant") and isinstance(item.get("content"), str):
                    task_context.append({"role": item["role"], "content": item["content"][:650]})
            task = task_context[-1]["content"] if task_context else "Mission non précisée."
            reports = []
            for worker_name, worker_instruction in workers:
                report = groq_call([
                    {"role": "system", "content": "Tu es un agent spécialisé indépendant de NDIAYE AI. Réponds en français, de façon concise et opérationnelle. Tu réalises uniquement ton analyse spécialisée, pas la synthèse finale. " + worker_instruction},
                    *task_context[-3:],
                ], 420)
                reports.append({"agent": worker_name, "report": report})

            synthesis_prompt = (
                "Tu es le coordinateur principal et contrôleur qualité de NDIAYE AI. "
                "Deux agents ont réellement été interrogés séparément. Compare leurs résultats, "
                "résous les contradictions et produis une réponse finale unifiée, pratique et en français. "
                "Présente brièvement les agents mobilisés, leur contribution, puis le plan d'action, "
                "les risques et les validations nécessaires. Ne prétends pas qu'une action externe a été exécutée. "
                "Toute publication, suppression, dépense ou action irréversible exige l'accord de l'utilisateur.\n\n"
                + "\n\n".join("RAPPORT DE " + r["agent"] + ":\n" + r["report"] for r in reports)
            )
            answer = groq_call([
                {"role": "system", "content": "Tu es le coordinateur final de NDIAYE AI. Intègre et contrôle les travaux des agents."},
                {"role": "user", "content": synthesis_prompt},
            ], 700)
            return jsonify({"reply": answer, "orchestration": {"mode": "multi-agent", "agents": [r["agent"] for r in reports], "stages": 3}})
        
        answer = groq_call(safe_messages, 1024)
        return jsonify({"reply": answer, "orchestration": {"mode": "single-agent", "agents": [agent], "stages": 1}})
    except requests.Timeout:
        return jsonify({"error": "Le moteur IA met trop de temps à répondre. Réessaie."}), 504
    except Exception:
        app.logger.exception("Groq provider request failed")
        return jsonify({"error": "Impossible de joindre le moteur IA pour le moment."}), 502

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "10000")))

# GitHub integration: authenticated, read-only foundation. Token stays on Render.
SUPABASE_URL = "https://rrzqbhmrcbwistqykwyi.supabase.co"
SUPABASE_PUBLISHABLE_KEY = "sb_publishable_5z4bXXBvYPKjdairsjNiKQ_M66iJg8T"
GITHUB_API = "https://api.github.com"

def authenticated_user():
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        return None
    try:
        check = requests.get(
            SUPABASE_URL + "/auth/v1/user",
            headers={"apikey": SUPABASE_PUBLISHABLE_KEY, "Authorization": auth},
            timeout=10,
        )
        return check.json() if check.status_code == 200 else None
    except requests.RequestException:
        return None

def github_headers():
    token = os.getenv("GITHUB_TOKEN")
    if not token:
        return None
    return {
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }

@app.get("/api/github/status")
def github_status():
    if not authenticated_user():
        return jsonify({"error": "Session invalide. Reconnectez-vous."}), 401
    connected = bool(os.getenv("GITHUB_TOKEN"))
    return jsonify({
        "connected": connected,
        "mode": "read-only",
        "message": "GitHub connecté." if connected else
                   "Ajoutez GITHUB_TOKEN dans les variables Render pour activer la lecture GitHub."
    })

@app.get("/api/github/repos")
def github_repositories():
    if not authenticated_user():
        return jsonify({"error": "Session invalide. Reconnectez-vous."}), 401
    headers = github_headers()
    if not headers:
        return jsonify({"error": "Connexion GitHub non configurée. Ajoutez GITHUB_TOKEN dans Render."}), 503
    try:
        result = requests.get(
            GITHUB_API + "/user/repos",
            headers=headers,
            params={"sort": "updated", "per_page": 50, "affiliation": "owner,collaborator"},
            timeout=15,
        )
        if result.status_code >= 400:
            return jsonify({"error": "GitHub a refusé la demande. Vérifiez les autorisations du jeton."}), 502
        repos = [{
            "full_name": item.get("full_name"),
            "private": item.get("private"),
            "default_branch": item.get("default_branch"),
            "html_url": item.get("html_url"),
            "updated_at": item.get("updated_at"),
        } for item in result.json()]
        return jsonify({"repositories": repos})
    except requests.RequestException:
        return jsonify({"error": "Impossible de joindre GitHub pour le moment."}), 502

@app.get("/api/github/file")
def github_read_file():
    if not authenticated_user():
        return jsonify({"error": "Session invalide. Reconnectez-vous."}), 401
    headers = github_headers()
    if not headers:
        return jsonify({"error": "Connexion GitHub non configurée. Ajoutez GITHUB_TOKEN dans Render."}), 503
    repository = request.args.get("repo", "").strip()
    path = request.args.get("path", "").strip()
    ref = request.args.get("ref", "").strip()
    if not repository or repository.count("/") != 1 or not path or path.startswith("/") or ".." in path.split("/"):
        return jsonify({"error": "Dépôt ou chemin de fichier invalide."}), 400
    url = GITHUB_API + "/repos/" + repository + "/contents/" + requests.utils.quote(path, safe="/")
    try:
        result = requests.get(url, headers=headers, params={"ref": ref} if ref else None, timeout=15)
        if result.status_code == 404:
            return jsonify({"error": "Fichier introuvable ou accès refusé."}), 404
        if result.status_code >= 400:
            return jsonify({"error": "GitHub a refusé la lecture du fichier."}), 502
        item = result.json()
        if item.get("type") != "file":
            return jsonify({"error": "Le chemin demandé ne correspond pas à un fichier."}), 400
        import base64
        content = base64.b64decode(item.get("content", "")).decode("utf-8", errors="replace")
        return jsonify({
            "repository": repository, "path": item.get("path"),
            "sha": item.get("sha"), "content": content,
            "html_url": item.get("html_url"),
        })
    except requests.RequestException:
        return jsonify({"error": "Impossible de joindre GitHub pour le moment."}), 502
