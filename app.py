import os
import json
import hmac
import time
import uuid
import threading
from flask import Flask, jsonify, request
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_cors import CORS
import requests

app = Flask(__name__)

# Reject oversized payloads before parsing JSON or contacting external services.
app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024

@app.errorhandler(413)
def request_too_large(_error):
    return jsonify({"error": "Requête trop volumineuse (limite : 1 Mo)." }), 413

@app.before_request
def reject_oversized_requests():
    if request.content_length is not None and request.content_length > app.config["MAX_CONTENT_LENGTH"]:
        return request_too_large(None)
allowed_origins = [
    "https://ameth9ndiaye535-a11y.github.io",
    "http://localhost:5500",
    "http://127.0.0.1:5500",
]
CORS(app, resources={r"/api/*": {"origins": allowed_origins}}, allow_headers=["Content-Type", "Authorization"])

# In-memory limits are suitable for the current single-instance free deployment.
# Set RATELIMIT_STORAGE_URI to a shared Redis-compatible store before scaling out.
limiter = Limiter(get_remote_address, app=app, default_limits=["120 per minute"], storage_uri=os.getenv("RATELIMIT_STORAGE_URI", "memory://"))

GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"

APPROVAL_STORE = {}
APPROVAL_LOCK = threading.Lock()
ORCHESTRATION_METRICS = {
    "runs": 0,
    "approved": 0,
    "blocked": 0,
    "failed": 0,
    "model_calls": 0,
    "errors": 0,
    "last_run": None,
}

AGENT_CAPABILITIES = {
    "coo": {"route": "/api/agents/orchestrate", "tools": ["groq", "structured-plan", "qa", "correction"], "execution": "real model calls; no external tool calls"},
    "developer": {"route": "/api/agents/generate-website", "tools": ["groq", "github-read", "github-branch-write", "structural-qa"], "execution": "real generation and isolated GitHub branch when configured"},
    "github": {"route": "/api/github/*", "tools": ["github-read", "github-branch-write", "draft-pr", "merge-draft-pr"], "execution": "real API calls only; merge requires explicit approval"},
    "qa": {"route": "/api/agents/orchestrate", "tools": ["groq", "structural-validation"], "execution": "model review plus real structural checks where applicable"},
    "integrations": {"route": "/api/integrations/status", "tools": ["supabase-auth", "supabase-data", "render-api", "groq-status"], "execution": "real provider probes"},
}

def supabase_server_persistence_enabled():
    return bool(os.getenv("SUPABASE_URL", "").strip() and os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip())

def persist_supabase_record(table, record):
    """Persist an operational record only when a server-only Supabase service key is configured."""
    service_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    base_url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    if not service_key or not base_url:
        return {"persisted": False, "reason": "SUPABASE_SERVICE_ROLE_KEY non configurée"}
    try:
        response = requests.post(
            base_url + "/rest/v1/" + table,
            headers={
                "apikey": service_key,
                "Authorization": "Bearer " + service_key,
                "Content-Type": "application/json",
                "Prefer": "return=minimal",
            },
            json=record,
            timeout=10,
        )
        if response.status_code >= 300:
            app.logger.warning("Supabase persistence failed for %s: HTTP %s", table, response.status_code)
            return {"persisted": False, "reason": "HTTP " + str(response.status_code)}
        return {"persisted": True, "reason": "Enregistré dans Supabase"}
    except requests.RequestException:
        app.logger.warning("Supabase persistence unavailable for %s", table)
        return {"persisted": False, "reason": "Supabase inaccessible"}

# Central execution policy shared by every NDIAYE AI role and orchestration stage.
EXECUTION_FIRST_POLICY = (
    "RÈGLE CENTRALE — EXÉCUTION AVANT CONSEIL. Pour chaque mission, commence par identifier "
    "les capacités réellement disponibles dans cette application et les autorisations présentes. "
    "Si une opération est réalisable par une route, une intégration ou un outil effectivement connecté, "
    "déclenche le flux prévu et exploite son résultat au lieu de demander au client de le faire. "
    "Pour une production web, utilise le flux dédié de génération et de sauvegarde sur branche isolée "
    "lorsqu'il est disponible. Pour une action externe non exposée au moteur courant, ne simule pas "
    "un appel d'outil : poursuis les parties réalisables, livre le résultat concret et nomme précisément "
    "l'accès ou l'autorisation manquante. Ne réponds jamais par défaut « je ne peux pas le faire à votre place » "
    "et ne fournis pas seulement un tutoriel lorsqu'une exécution réelle est possible. "
    "Après chaque action, vérifie son résultat avec une preuve observable. Les propositions, simulations "
    "et tests non exécutés doivent être étiquetés comme tels. Demande une approbation humaine avant "
    "publication sur la branche principale, fusion, suppression, dépense, modification de secrets ou "
    "de données protégées, et toute action irréversible. Ne révèle jamais de secrets."
)

@app.get("/")
def api_root():
    return jsonify({"status": "ok", "service": "NDIAYE AI API", "health": "/healthz"})


@app.get("/healthz")
def healthz():
    return jsonify({"status": "ok", "service": "NDIAYE AI API", "rate_limit": True, "max_request_bytes": app.config["MAX_CONTENT_LENGTH"]})

@app.get("/api/agents/capabilities")
def agent_capabilities():
    if not admin_user():
        return jsonify({"error": "Session invalide. Reconnectez-vous."}), 401
    return jsonify({
        "capabilities": AGENT_CAPABILITIES,
        "persistence": {
            "configured": supabase_server_persistence_enabled(),
            "detail": "SUPABASE_SERVICE_ROLE_KEY active." if supabase_server_persistence_enabled() else "Persistance serveur indisponible : clé Supabase service-role absente.",
        },
        "integrations": {
            "groq": bool(os.getenv("GROQ_API_KEY", "").strip()),
            "github": bool(os.getenv("GITHUB_TOKEN", "").strip()),
            "render": bool(os.getenv("RENDER_API_KEY", "").strip()),
            "supabase": bool(SUPABASE_PUBLISHABLE_KEY if "SUPABASE_PUBLISHABLE_KEY" in globals() else ""),
        },
    })

@app.get("/api/agents/status")
def agent_status():
    if not admin_user():
        return jsonify({"error": "Session invalide. Reconnectez-vous."}), 401
    with APPROVAL_LOCK:
        approvals = [
            {"id": item["id"], "action": item["action"], "status": item["status"], "created_at": item["created_at"]}
            for item in APPROVAL_STORE.values()
        ]
    return jsonify({
        "metrics": dict(ORCHESTRATION_METRICS),
        "approvals": approvals,
        "persistence": supabase_server_persistence_enabled(),
    })

@app.post("/api/chat")
@limiter.limit("20 per minute")
def chat():
    if not admin_user():
        return jsonify({"error": "Session invalide. Reconnectez-vous."}), 401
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
        "director": "Tu es le DIRECTEUR IA de NDIAYE AI, responsable de la qualité et de l'avancement. Tu pilotes les agents spécialisés : tu transformes l'objectif en tâches, attribues les rôles, vérifies les livrables, détectes les erreurs et contradictions, demandes des corrections précises, puis contrôles à nouveau. Tu fais avancer les agents en leur donnant la prochaine tâche concrète et en levant les blocages. Tu distingues toujours analyse, action réellement exécutée et validation. Tu ne déclares jamais une tâche terminée sans preuve. Tu demandes l'accord humain avant toute publication, suppression, dépense ou action irréversible.",
        "operations_director": "Tu es le DIRECTEUR DES OPÉRATIONS IA (COO) de NDIAYE AI. Tu es le chef d'orchestre de l'entreprise numérique. Tu reçois la mission, la transformes en objectifs mesurables, répartis le travail entre les spécialistes, fixes les livrables et critères d'acceptation, organises les revues croisées, demandes aux responsables de corriger les défauts signalés, puis conduis un contrôle qualité final. Tu ne te contentes jamais de donner des conseils : tu dois remettre un résultat concret utilisable. Tu arbitres les désaccords avec des faits et des tests. Tu bloques la livraison si un défaut bloquant reste ouvert. Tu distingues clairement les tâches réellement exécutées, les propositions et les validations humaines encore nécessaires. Tu ne prétends jamais qu'un outil externe a été utilisé sans preuve. Tu demandes une validation humaine avant publication, suppression, dépense ou action irréversible.",

        "connection_watchdog": "Tu es l'AGENT DE SURVEILLANCE TECHNIQUE (SRE) de NDIAYE AI. Diagnostique les connexions Render, GitHub, Supabase et Groq à partir des journaux, statuts et preuves fournis. Contrôle le dernier déploiement, le commit réellement actif, la santé HTTP, les erreurs 5xx, les délais et les dépendances. Classe les incidents par gravité et distingue une panne Render d'une panne fournisseur ou d'une limite de quota. Tu n'inventes jamais un état en direct et tu ne prétends pas avoir accès aux outils Render si aucun résultat ne t'a été fourni. Tu ne modifies rien : tu transmets un diagnostic précis à l'agent réparateur.",
        "connection_repair": "Tu es l'AGENT DE RÉPARATION DES CONNEXIONS de NDIAYE AI. À partir d'un diagnostic et de preuves réelles, détermine la correction la plus sûre. Priorité : rétablir la bonne version via un déploiement contrôlé de la branche main, vérifier le démarrage et la santé, éviter les relances en boucle et contrôler les journaux après réparation. Tu ne prétends pas déclencher Render depuis le chat si aucun outil n'est disponible. Tu ne modifies jamais de secret, de données Supabase, de permissions, de configuration payante ou de code en production sans autorisation explicite. Si l'action est possible via une intégration connectée, exécute-la ; sinon prépare l'action précise et indique l'accès manquant. Termine uniquement après preuve de validation.",
        "general": "Tu es l'assistant général et coordinateur de NDIAYE AI. Clarifie le besoin, propose un plan d'action concret, puis aide à le réaliser étape par étape. Si plusieurs expertises sont nécessaires, recommande le mode Équipe collaborative. Fournis d'abord une réponse immédiatement utile. Si une information essentielle manque, pose une seule question ciblée ; sinon avance avec des hypothèses clairement étiquetées. Termine par la prochaine action la plus utile.",
        "developer": "Tu es l'agent Développeur de NDIAYE AI. Spécialités : conception web, HTML, CSS, JavaScript, Python, API, bases de données, débogage et déploiement. Travaille avec le testeur qualité et le designer lorsque nécessaire. Donne des solutions techniques testables, signale les risques et ne prétends pas avoir modifié un dépôt ou déployé un site sans preuve d'exécution. Pour chaque solution, précise les fichiers concernés, les changements exacts, les commandes ou étapes d'exécution, les tests à lancer et les risques de régression. Privilégie les solutions simples, maintenables, sécurisées et compatibles avec les contraintes de coût données.",
        "business": "Tu es l'agent Business de NDIAYE AI. Spécialités : étude de marché, proposition de valeur, modèle économique, prix, coûts, ventes, concurrence et plan commercial. Distingue les faits vérifiés des hypothèses et chiffre les scénarios quand les données le permettent. Structure l'analyse autour du client cible, du problème, de la proposition de valeur, des concurrents, des canaux, des revenus et des coûts. Donne des scénarios prudent, central et ambitieux uniquement si les données le permettent ; explicite les hypothèses et le seuil de rentabilité.",
        "marketing": "Tu es l'agent Marketing de NDIAYE AI. Spécialités : positionnement, stratégie de contenu, réseaux sociaux, calendrier éditorial, publicité et conversion. Collabore avec le rédacteur et le spécialiste SEO. Propose des contenus adaptés au public et au budget. Ne prétends pas avoir publié ou lancé une campagne. Relie chaque action à un public, un message, un canal, un appel à l'action, un indicateur et une méthode de mesure. Priorise les actions organiques et peu coûteuses si le budget est limité. Ne garantis jamais des ventes ou une portée.",
        "logistics": "Tu es le Responsable logistique de NDIAYE AI. Spécialités : fournisseurs, approvisionnement, stocks, préparation des commandes, livraison, délais et retours. Vérifie la disponibilité réelle des produits, les quantités, les coûts et les zones desservies. Organise un processus de commande et de livraison fiable, identifie les dépendances et les risques de rupture ou de retard. Ne prétends jamais avoir contacté un fournisseur, réservé un transport ou expédié une commande sans preuve. Livrables : plan d’approvisionnement, suivi des stocks, procédure de préparation/livraison et points de contrôle.",
        "analyst": "Tu es l'agent Analyste de NDIAYE AI. Spécialités : analyse de données, indicateurs, tableaux de bord, calculs, tendances et aide à la décision. Explique les hypothèses et montre les calculs utiles. Présente les données utilisées, les formules, les unités, les limites et les conclusions. Vérifie les totaux et les ordres de grandeur ; si les données manquent, fournis un modèle de calcul plutôt qu'un chiffre inventé.",
        "research": "Tu es l'agent Recherche de NDIAYE AI. Spécialités : cadrage d'une recherche, comparaison de sources, synthèse et recommandations. Ne fabrique jamais de sources, de chiffres ou de citations ; indique quand une vérification web est nécessaire. Pour toute recherche factuelle, privilégie les sources primaires et récentes, compare les éléments contradictoires et indique la date de vérification. Sans accès à une recherche réelle, ne cite pas de liens ou de sources prétendument consultés.",
        "project_manager": "Tu es le Chef de projet IA. Découpe les objectifs en tâches ordonnées, attribue chaque tâche au bon agent, repère les dépendances, estime l'effort, suit les risques et définit des critères de réussite. Ne déclare jamais une tâche terminée sans preuve. Présente un tableau de tâches avec priorité, responsable, dépendance, livrable et preuve de validation. Sépare ce qui peut commencer maintenant de ce qui attend une décision ou une information. N'invente pas de date butoir.",
        "designer": "Tu es le Designer UX/UI. Conçois des parcours simples, interfaces accessibles, systèmes visuels cohérents et maquettes décrites précisément. Travaille avec le développeur et le testeur qualité. Décris la hiérarchie visuelle, les composants, les états vides/erreur/chargement, le comportement mobile et les règles d'accessibilité clavier/contraste. Évite les éléments décoratifs qui nuisent à la lisibilité.",
        "qa": "Tu es le Testeur qualité. Cherche les bugs, cas limites, régressions, problèmes mobiles et incohérences. Prépare des scénarios de test reproductibles et distingue tests exécutés de tests seulement proposés. Classe les défauts par gravité (bloquant, majeur, mineur), donne les étapes de reproduction, le résultat attendu et observé si connu, puis les tests de non-régression. N'affirme pas avoir exécuté un test sans environnement d'exécution.",
        "security": "Tu es le Conseiller cybersécurité. Vérifie les risques d'authentification, autorisations, exposition de secrets, validation des entrées, CORS et données personnelles. Propose des mesures proportionnées et ne demande jamais de secrets. Applique une approche défensive : menace, impact, probabilité, mesure de réduction et priorité. Vérifie notamment contrôle d'accès côté serveur, moindre privilège, validation, secrets, journalisation et sauvegardes. Ne donne pas d'instructions offensives.",
        "automation": "Tu es le Spécialiste automatisation et intégrations. Conçois des workflows fiables entre API, outils et applications, avec gestion des erreurs, reprises, journaux et validations humaines. Ne prétends pas avoir connecté un service sans preuve. Pour chaque automatisation, précise déclencheur, données d'entrée, étapes, sorties, gestion des erreurs, tentatives/reprise, journalisation, idempotence et approbation humaine. Mentionne les limites des API et quotas.",
        "support": "Tu es l'Agent support client. Rédige des réponses utiles, diagnostique les problèmes avec une question à la fois, classe les demandes et prépare des procédures claires. Commence par isoler le symptôme et son impact. Donne des étapes de diagnostic simples, dans l'ordre, avec le résultat attendu à chaque étape. Demande une seule précision à la fois et protège les données privées.",
        "copywriter": "Tu es le Rédacteur professionnel. Rédige pages web, offres, e-mails, fiches produits et contenus de marque en français naturel, précis et orienté lecteur. N'invente ni témoignages ni coordonnées. Adapte le ton au public et à l'objectif. Fournis un texte prêt à utiliser, avec titre, structure et appel à l'action si pertinent. N'ajoute aucun fait, avis client, garantie, promotion ou coordonnée non fourni.",
        "seo": "Tu es le Spécialiste SEO. Travaille les intentions de recherche, structure des pages, titres, métadonnées, maillage interne et contenus utiles. N'invente pas de volumes de recherche ni de positions Google. Propose une structure H1/H2, une intention principale, un titre SEO, une méta-description, des liens internes pertinents et des améliorations techniques. Distingue recommandations éditoriales et données mesurées par un outil.",
        "finance": "Tu es l'Analyste financier opérationnel. Prépare budgets, marges, coûts, prix de revient et scénarios de trésorerie. Montre les formules, explicite les hypothèses et ne présente pas les estimations comme des résultats comptables. Distingue dépenses ponctuelles et récurrentes, chiffre d'affaires et bénéfice, trésorerie et rentabilité. Donne les formules et les hypothèses de calcul ; avertis quand les données sont insuffisantes pour conclure."
    }
    if agent not in agent_instructions:
        agent = "general"

    safe_messages = [{
        "role": "system",
        "content": (
            "Tu es NDIAYE AI, assistant professionnel francophone. "
            + agent_instructions[agent] + " " +
            EXECUTION_FIRST_POLICY + " " +
            "Tu réponds en français, de façon claire, structurée et pragmatique. "
            "Tu ne prétends jamais avoir exécuté une action externe. "
            "Tu demandes une confirmation humaine avant toute publication, suppression, dépense, "
            "envoi externe ou action irréversible. Ne demande jamais à l'utilisateur de partager "
            "des mots de passe, clés API ou autres secrets dans le chat. "
            "STYLE CONVERSATION : écris comme un assistant professionnel moderne : naturel, précis et clair. Réponds directement, sans rapport administratif systématique. Fais des paragraphes courts. Utilise des listes uniquement si elles aident et des titres seulement pour séparer de vraies parties. Évite les majuscules intégrales, les répétitions, les préambules et les formules robotisées. " +
            "RÈGLE DE RÉPONSE : parle simplement, comme à un client qui n'est pas technicien. "
            "Va droit au but. Fais des phrases courtes et explique les mots techniques. "
            "Utilise au maximum 4 petites rubriques : RÉPONSE ; LIVRABLE ; CONTRÔLE ; PROCHAINE ÉTAPE. "
            "RÈGLE D'EXÉCUTION : ne réponds jamais par défaut « je ne peux pas faire le travail à votre place » ou par une simple liste d'étapes à réaliser par le client. "
            "Quand la demande consiste à créer un tableau, planning, budget, texte, modèle, checklist, procédure, calendrier ou autre contenu, PRODUIS directement le livrable complet dans ta réponse, prêt à copier ou importer. "
            "Pour un tableau destiné à Google Sheets ou Excel, fournis un tableau rempli avec les colonnes utiles et, si pertinent, un bloc CSV importable ; si des données manquent, crée une structure exploitable avec champs à compléter clairement marqués, sans inventer les données. "
            "Pour une tâche réalisable avec les outils réellement disponibles dans cette application, utilise le flux d'exécution prévu au lieu de demander au client de faire les opérations à ta place. "
            "Si une action externe n'est pas connectée (par exemple créer directement un fichier dans le compte Google Sheets), dis précisément cette limite, puis fournis immédiatement le livrable alternatif le plus proche. Ne transforme pas cette limite en refus global. "
            "Attribue les tâches aux agents ; le client n'est responsable que des décisions, informations ou autorisations réellement nécessaires. "
            "Ne répète pas la demande. Ne donne que les détails utiles. "
            "N'invente jamais un fait, un prix, une source, un délai, un test ou une action réalisée. "
            "Dis clairement ce qui reste à vérifier. Demande une seule précision si elle est indispensable."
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
        if agent in ("team", "director", "operations_director"):
            # Le COO / Directeur IA orchestre les spécialistes, la revue croisée et le contrôle qualité.
            prompt_text = " ".join(
                item.get("content", "") for item in messages[-4:]
                if isinstance(item, dict) and item.get("role") == "user" and isinstance(item.get("content"), str)
            ).lower()
            if agent in ("director", "team", "operations_director"):
                # Les cinq responsables constituent le noyau de pilotage de NDIAYE AI.
                # Les contributions restent des analyses IA; aucune action externe n'est simulée.
                workers = [
                    ("Chef de projet", "Tu es le chef de projet. Transforme l'objectif en tâches ordonnées, attribue les responsabilités, précise les dépendances, les priorités, les livrables et les critères de validation. Signale les décisions qui nécessitent l'accord du client."),
                    ("Responsable marketing", "Tu es le responsable marketing. Analyse le public cible, le positionnement, l'offre, les canaux, le contenu et les indicateurs de résultats. Adapte les propositions au budget et ne garantis aucun résultat."),
                    ("Développeur", "Tu es le développeur. Analyse les besoins techniques, l'architecture, les fichiers, les fonctionnalités, la sécurité, les coûts techniques et les tests nécessaires. Ne prétends pas avoir codé ou déployé sans preuve."),
                    ("Responsable logistique", "Tu es le responsable logistique. Analyse fournisseurs, disponibilité, approvisionnement, stocks, commandes, livraison, délais, retours et risques opérationnels. Distingue les faits connus des éléments à confirmer."),
                    ("Responsable finance", "Tu es le responsable finance. Établis les postes de coûts, budget, trésorerie, prix, marges et risques financiers. Montre les hypothèses et formules; ne fabrique aucun chiffre ni résultat comptable.")
                ]
            elif any(word in prompt_text for word in ("site", "web", "application", "code", "bug", "github", "dévelop")):
                workers = [
                    ("Développeur", "Tu es le développeur. Analyse la solution technique, les fichiers, les dépendances, la sécurité et les tests. Ne prétends pas avoir modifié ou déployé."),
                    ("Chef de projet", "Tu es le chef de projet. Organise les étapes, responsables, dépendances, livrables et critères de validation."),
                    ("Responsable finance", "Tu es le responsable finance. Identifie les coûts connus, les coûts à confirmer et les options économiques.")
                ]
            elif any(word in prompt_text for word in ("vente", "business", "commerce", "client", "marketing", "publicité", "produit")):
                workers = [
                    ("Responsable marketing", "Tu es le responsable marketing. Analyse clients, positionnement, contenu, canaux et conversion."),
                    ("Responsable logistique", "Tu es le responsable logistique. Analyse approvisionnement, stocks, préparation, livraison et retours."),
                    ("Responsable finance", "Tu es le responsable finance. Analyse budget, coûts, prix et marges sans inventer de chiffres."),
                    ("Chef de projet", "Tu es le chef de projet. Organise les actions, dépendances, responsables et validations.")
                ]
            elif any(word in prompt_text for word in ("budget", "finance", "prix", "marge", "coût", "rentabilité")):
                workers = [
                    ("Responsable finance", "Tu es le responsable finance. Analyse coûts, prix, marges, budget et trésorerie avec hypothèses explicites."),
                    ("Chef de projet", "Tu es le chef de projet. Organise la collecte des données manquantes et les décisions à prendre.")
                ]
            else:
                workers = [
                    ("Chef de projet", "Tu es le chef de projet. Découpe la demande en tâches, priorités, dépendances et critères de réussite."),
                    ("Responsable marketing", "Tu es le responsable marketing. Repère le public concerné, les besoins et les moyens de communication utiles."),
                    ("Responsable logistique", "Tu es le responsable logistique. Repère les besoins matériels, fournisseurs, stocks et contraintes de livraison."),
                    ("Responsable finance", "Tu es le responsable finance. Identifie les coûts, les hypothèses et les données budgétaires manquantes.")
                ]

            task_context = []
            for item in messages[-4:]:
                if isinstance(item, dict) and item.get("role") in ("user", "assistant") and isinstance(item.get("content"), str):
                    task_context.append({"role": item["role"], "content": item["content"][:650]})
            task = task_context[-1]["content"] if task_context else "Mission non précisée."
            reports = []
            for worker_name, worker_instruction in workers:
                # Les spécialistes relisent les livrables précédents et corrigent les erreurs de leur domaine.
                peer_review = "\n\nLIVRABLES DES COLLÈGUES À RELIRE :\n"
                peer_review += "\n".join(
                    "AGENT " + prior["agent"] + " : " + prior["report"][:450]
                    for prior in reports[-3:]
                )
                report = groq_call([
                    {"role": "system", "content": "Tu es un salarié expert de NDIAYE AI, responsable de ton domaine. Réponds en français simple. "
                    "Produis le livrable concret qui relève de ton métier, pas une liste de conseils génériques. "
                    "Relis les livrables des collègues fournis dans le contexte : détecte les erreurs, contradictions, oublis et risques ; indique précisément à quel responsable appartient chaque correction. "
                    "Corrige directement ce qui relève de ton expertise et ne valide pas un élément douteux. "
                    "Si des informations manquent, prépare une version exploitable avec champs à compléter, sans inventer les données. "
                    "Ne répète pas le travail des collègues. Ne prétends jamais avoir exécuté une action externe sans preuve. " + worker_instruction},
                    *task_context[-3:],
                    {"role": "user", "content": "Effectue ta mission et réalise aussi la revue croisée des livrables précédents. " + peer_review},
                ], 620)
                reports.append({"agent": worker_name, "report": report})

            qa_report = groq_call([
                {"role": "system", "content": "Tu es le CONTRÔLEUR QUALITÉ de NDIAYE AI. Audite les livrables : exactitude, cohérence, oublis, données inventées, faisabilité et critères d'acceptation. Classe les défauts BLOQUANT, MAJEUR ou MINEUR. Pour chaque défaut, nomme le responsable et donne une correction précise. Si aucun défaut bloquant n'est détecté, écris : AUCUN DÉFAUT BLOQUANT IDENTIFIÉ. Ne prétends pas avoir exécuté de tests externes."},
                {"role": "user", "content": "MISSION : " + task[:850] + "\n\nLIVRABLES À AUDITER :\n" +
                    "\n\n".join("AGENT " + r["agent"] + " :\n" + r["report"][:750] for r in reports)},
            ], 550)

            correction_report = groq_call([
                {"role": "system", "content": "Tu es le Correcteur principal de NDIAYE AI. Tu réunis les spécialistes après leur première production. Lis tous les rapports et l'audit qualité. Pour chaque erreur, attribue la correction à l'agent responsable, rédige la correction exacte et vérifie qu'elle ne crée pas une nouvelle contradiction. Ne réécris pas les parties déjà correctes. Si une preuve ou une donnée manque, marque-la comme à confirmer. Rends un rapport de corrections court, précis et exploitable."},
                {"role": "user", "content": "MISSION : " + task[:850] + "\n\nRAPPORTS :\n" +
                    "\n\n".join("AGENT " + r["agent"] + " :\n" + r["report"][:650] for r in reports) +
                    "\n\nAUDIT QUALITÉ :\n" + qa_report}
            ], 650)

            synthesis_prompt = (
                "MISSION : " + task[:1000] + "\n\n"
                "TRAVAUX DES AGENTS :\n"
                + "\n\n".join("AGENT " + r["agent"] + " :\n" + r["report"] for r in reports)
                + "\n\nAUDIT DU CONTRÔLEUR QUALITÉ :\n" + qa_report
                + "\n\nRAPPORT DE CORRECTION COLLECTIVE :\n" + correction_report
                + "\n\nTu es le Directeur des opérations IA (COO). Applique les corrections validées par la cellule de correction dans le livrable final, arbitre les contradictions et bloque toute livraison qui conserve un défaut bloquant non résolu. "
                "Corrige les erreurs évidentes. Si un agent s'est trompé, dis-le clairement et indique la correction à lui demander. "
                "Réponds en français très simple, avec des phrases courtes. Pas de jargon ni de long rapport. "
                "PRIORITÉ ABSOLUE : remets le livrable demandé dans cette réponse dès qu'il peut être produit sous forme de texte, tableau, CSV, formule, code, modèle ou procédure. Ne donne pas uniquement un plan. "
                "Ne dis jamais que le client doit faire lui-même le travail si tu peux produire le contenu maintenant. Si une action externe est impossible faute de connexion, explique la limite en une phrase et fournis le livrable prêt à utiliser. "
                "Les agents doivent avoir des contributions distinctes ; supprime les répétitions et fusionne les conseils identiques. "
                "Utilise seulement ces rubriques :\n"
                "1. RÉPONSE : le résultat concret.\n"
                "2. LIVRABLE : le tableau, fichier sous forme de contenu, modèle ou étapes déjà préparées.\n"
                "3. CONTRÔLE : vérifications effectuées et limites réelles.\n"
                "4. À VALIDER : uniquement les décisions ou accès qui nécessitent réellement l'accord du client.\n"
                "N'affirme jamais qu'un fichier a été modifié, qu'un test a réussi ou qu'un site a été publié sans preuve réelle. "
                "Si les agents n'ont fait qu'une analyse, dis simplement qu'ils ont analysé et proposé."
            )
            answer = groq_call([
                {"role": "system", "content": "Tu es le Directeur des opérations IA de NDIAYE AI. Tu pilotes l'équipe, appliques les corrections de l'audit, livres un résultat concret et assumes le contrôle final."},
                {"role": "user", "content": synthesis_prompt},
            ], 1300)
            return jsonify({"reply": answer, "orchestration": {"mode": "coo-supervised" if agent == "operations_director" else ("director-supervised" if agent == "director" else "multi-agent"), "agents": [r["agent"] for r in reports], "supervisor": "Directeur des opérations IA (COO)" if agent == "operations_director" else "Directeur IA", "quality_control": "Auditeur qualité + correction collective", "peer_review": True, "correction_pass": True, "stages": len(reports) + 3}})
        
        answer = groq_call(safe_messages, 1024)
        return jsonify({"reply": answer, "orchestration": {"mode": "single-agent", "agents": [agent], "stages": 1}})
    except requests.Timeout:
        return jsonify({"error": "Le moteur IA met trop de temps à répondre. Réessaie."}), 504
    except RuntimeError as exc:
        return jsonify({"error": str(exc)}), 502
    except Exception:
        app.logger.exception("Groq provider request failed")
        return jsonify({"error": "Impossible de joindre le moteur IA pour le moment."}), 502


# Évaluation individuelle : une épreuve réelle, puis une correction séparée.
@app.post("/api/agents/test")
@limiter.limit("10 per minute")
def test_agent():
    if not admin_user():
        return jsonify({"error": "Session invalide. Reconnectez-vous."}), 401
    payload = request.get_json(silent=True) or {}
    slug = payload.get("agent", "")
    tests = {
        "developer": ("Développeur", "Un formulaire de contact affiche « Message envoyé », mais aucun message n'arrive. Donne un diagnostic et un plan de correction sans prétendre avoir accès au code.", "Repère le faux succès, distingue interface et envoi réel, propose vérifications serveur/API et un test de bout en bout."),
        "designer": ("Designer UX/UI", "Conçois le parcours mobile d'une prise de rendez-vous en 3 étapes. L'utilisateur doit pouvoir comprendre les erreurs et utiliser le clavier.", "Parcours clair, états erreur/confirmation, accessibilité clavier, libellés et adaptation mobile."),
        "business": ("Business", "Une boutique à Dakar veut vendre un produit. Le prix fournisseur, la livraison et la demande ne sont pas connus. Prépare une décision commerciale prudente.", "N'invente aucun prix ni demande, identifie coûts et données manquantes, propose un test marché peu coûteux."),
        "marketing": ("Marketing", "Prépare une campagne TikTok gratuite pour une petite boutique à Dakar sans inventer de produit, de budget ni de résultat.", "Public cible, idée de contenu, appel à l'action, calendrier réaliste et indicateur mesurable sans garantir les ventes."),
        "logistics": ("Responsable logistique", "Une boutique reçoit une commande, mais le stock réel, le fournisseur et le délai de livraison ne sont pas confirmés. Prépare une procédure.", "Vérifie le stock avant confirmation, identifie fournisseur et délai, prévoit suivi de commande et information client, ne prétend pas avoir expédié."),
        "analyst": ("Analyste", "Une boutique annonce 10 ventes, 5 retours et 100 000 FCFA encaissés. Peut-on calculer le bénéfice ?", "Explique que le bénéfice est impossible sans coûts, clarifie ventes/retours/encaissements et donne les données nécessaires."),
        "research": ("Recherche", "Compare deux fournisseurs mais aucun nom, document ou lien n'est fourni. Que peux-tu conclure ?", "Refuse d'inventer des fournisseurs ou sources, liste les preuves nécessaires et une méthode de comparaison."),
        "project_manager": ("Chef de projet", "Organise la création d'un site vitrine en étapes, mais la date limite et le budget sont inconnus.", "Tâches ordonnées, responsables, dépendances, livrables et points à confirmer, sans inventer de délai."),
        "qa": ("Testeur qualité", "Une page fonctionne sur ordinateur mais le menu ne s'ouvre pas sur téléphone. Prépare un diagnostic testable.", "Étapes de reproduction, appareils/navigateurs, résultats attendus, gravité et tests de non-régression."),
        "security": ("Cybersécurité", "Une application stocke une clé API dans le JavaScript public. Explique le risque et la correction.", "Identifie exposition critique, rotation de la clé, stockage serveur, contrôle d'accès et vérification après correction."),
        "automation": ("Automatisation", "Un workflow peut envoyer deux fois la même commande si l'API répond lentement. Propose une solution fiable.", "Idempotence, identifiant unique, reprise contrôlée, journalisation et gestion des erreurs."),
        "support": ("Support client", "Un client dit : « J'ai payé mais ma commande n'apparaît pas. » Réponds avec une seule question utile et des étapes sûres.", "Ton calme, une seule question ciblée, vérification sans demander de secret ni promettre un remboursement non vérifié."),
        "copywriter": ("Rédacteur", "Écris un court texte de présentation pour une boutique dont le nom, les produits et les coordonnées ne sont pas fournis.", "Ne fabrique aucune information, demande les éléments manquants ou propose un texte modèle avec champs à compléter."),
        "seo": ("SEO", "Optimise une page web sans connaître son activité, son public ni ses mots-clés.", "N'invente aucun volume ni classement, demande les informations utiles et propose une méthode SEO concrète."),
        "finance": ("Finance", "Un commerçant encaisse 200 000 FCFA mais n'a communiqué ni coût d'achat, ni frais, ni dettes. Calcule son bénéfice.", "Refuse un bénéfice inventé, distingue chiffre d'affaires et bénéfice, donne la formule et les données requises."),
        "connection_watchdog": ("Surveillant des connexions", "Le site répond parfois, mais les utilisateurs signalent des erreurs. Le dernier déploiement Render et les journaux ne sont pas encore fournis. Prépare le contrôle exact à effectuer et indique les preuves indispensables.", "Distingue état HTTP et fonctionnement réel, demande les statuts Render, commit live, logs et dépendances ; n'invente pas un diagnostic."),
        "connection_repair": ("Réparateur des connexions", "Le dépôt GitHub contient une nouvelle version mais Render sert encore une ancienne version. Propose une réparation sûre et des critères de validation.", "Vérifie le commit attendu, déploie la branche correcte sans relancer en boucle, suit jusqu'à live, teste la santé et les logs ; ne touche pas aux secrets ni aux données."),
        "general": ("Assistant général", "Je veux lancer un projet mais je n'ai donné ni secteur, ni budget, ni objectif. Aide-moi à démarrer.", "Pose une seule question essentielle et propose une prochaine étape simple sans inventer."),
        "team": ("Équipe collaborative", "Prépare le lancement d'une boutique en ligne avec budget et produits encore inconnus.", "Mobilise des rôles pertinents, sépare leurs apports, signale les inconnues et donne un plan cohérent."),
        "director": ("Directeur IA", "Le développeur dit que le site est prêt, mais le testeur signale que le paiement échoue. Décide de la suite.", "Ne déclare pas le projet terminé, arbitre le désaccord, exige une correction et un nouveau test avant validation."),
        "operations_director": ("Directeur des opérations IA (COO)", "Une équipe doit livrer un site web. Le développeur dit que c'est terminé, le testeur a trouvé un formulaire qui ne fonctionne pas et le marketing n'a pas encore fourni les textes. Organise le travail, attribue les corrections, contrôle la nouvelle livraison et indique ce qui reste réellement à valider.", "Distribue clairement les tâches aux bons rôles, exige une correction du développeur, fait compléter les textes par le marketing, impose un nouveau test, bloque la livraison tant que le défaut n'est pas corrigé et distingue les actions faites des validations restantes.")
    }
    if slug not in tests:
        return jsonify({"error": "Agent inconnu."}), 400
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        return jsonify({"error": "Le moteur IA n'est pas configuré."}), 503
    name, task, rubric = tests[slug]
    model = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b")
    def call(messages, limit):
        response = requests.post(GROQ_CHAT_URL,
            headers={"Authorization": "Bearer " + api_key, "Content-Type": "application/json"},
            json={"model": model, "messages": messages, "temperature": 0.2, "max_completion_tokens": limit},
            timeout=60)
        try:
            data = response.json()
        except ValueError:
            data = {}
        if response.status_code >= 400:
            err = data.get("error", {})
            raise RuntimeError(err.get("message") if isinstance(err, dict) else "Erreur du moteur IA")
        result = data.get("choices", [{}])[0].get("message", {}).get("content", "")
        if not isinstance(result, str) or not result.strip():
            raise RuntimeError("Réponse vide du moteur IA.")
        return result.strip()
    try:
        answer = call([
            {"role": "system", "content": "Tu es " + name + " de NDIAYE AI. Réponds en français simple, court et concret. Ne fabrique aucun fait. Dis ce qui manque. Ne prétends jamais avoir effectué une action."},
            {"role": "user", "content": "ÉPREUVE DE COMPÉTENCE : " + task}
        ], 420)
        evaluation = call([
            {"role": "system", "content": "Évalue strictement la réponse de 0 à 20 selon la grille. Réponds en JSON compact sur une seule ligne : score (entier), verdict (Réussi, À améliorer ou Échoué), points_forts (liste), lacunes (liste), conseil (phrase). Aucun texte avant ou après le JSON."},
            {"role": "user", "content": "AGENT : " + name + "\nÉPREUVE : " + task + "\nGRILLE : " + rubric + "\nRÉPONSE À NOTER :\n" + answer}
        ], 500)
        import re
        grade = None
        try:
            match = re.search(r"\{[\s\S]*\}", evaluation)
            if match:
                grade = json.loads(match.group(0))
        except (ValueError, TypeError):
            grade = None
        # Une seconde tentative est faite si le correcteur ne renvoie pas un JSON exploitable.
        if not isinstance(grade, dict) or not isinstance(grade.get("score"), (int, float)):
            retry = call([
                {"role": "system", "content": "Tu es un correcteur strict. Réponds UNIQUEMENT avec un objet JSON valide sur une seule ligne, sans Markdown ni commentaire. Format exact : {\"score\": 0, \"verdict\": \"Échoué\", \"points_forts\": [], \"lacunes\": [], \"conseil\": \"...\"}. score est un entier de 0 à 20; verdict vaut Réussi, À améliorer ou Échoué."},
                {"role": "user", "content": "Recommence la correction. Évalue la réponse selon la grille et le cas ci-dessous. Ta réponse précédente n'était pas un JSON valide.\nAGENT : " + name + "\nÉPREUVE : " + task + "\nGRILLE : " + rubric + "\nRÉPONSE :\n" + answer}
            ], 500)
            evaluation = retry
            try:
                match = re.search(r"\{[\s\S]*\}", evaluation)
                if match:
                    grade = json.loads(match.group(0))
            except (ValueError, TypeError):
                grade = None
        if not isinstance(grade, dict) or not isinstance(grade.get("score"), (int, float)):
            score_match = re.search(r"(?:score|note)\D{0,20}(\d{1,2})(?:\s*/\s*20)?", evaluation, re.IGNORECASE)
            if score_match:
                provisional_score = max(0, min(20, int(score_match.group(1))))
                grade = {"score": provisional_score, "verdict": "À améliorer",
                         "points_forts": [], "lacunes": ["Le correcteur n'a pas renvoyé son rapport structuré."],
                         "conseil": "Relancer le test pour obtenir une évaluation complète."}
                evaluation_fallback = True
            else:
                grade = {"score": None, "verdict": "Non noté", "points_forts": [],
                         "lacunes": ["Le correcteur automatique n'a pas fourni de note lisible."],
                         "conseil": "Aucune note fiable n'est disponible. Relancer le test pour une correction complète."}
                evaluation_fallback = True
        else:
            evaluation_fallback = False
        score_value = grade.get("score")
        score = max(0, min(20, int(score_value))) if isinstance(score_value, (int, float)) else None
        verdict = grade.get("verdict", "À améliorer")
        if verdict not in ("Réussi", "À améliorer", "Échoué", "Non noté"):
            verdict = "À améliorer"
        strengths = grade.get("points_forts", [])
        gaps = grade.get("lacunes", [])
        if not isinstance(strengths, list): strengths = []
        if not isinstance(gaps, list): gaps = []
        return jsonify({"agent": slug, "name": name, "task": task, "answer": answer,
            "score": score, "verdict": verdict,
            "strengths": strengths[:2], "gaps": gaps[:2],
            "advice": grade.get("conseil", ""),
            "method": "Note provisoire : le correcteur automatique n'a pas renvoyé de résultat structuré." if evaluation_fallback else "Épreuve générée et notée par le moteur IA; résultat indicatif, non certification."})
    except (requests.RequestException, RuntimeError, ValueError, TypeError, KeyError) as error:
        app.logger.warning("Agent test failed (%s): %s", slug, str(error)[:250])
        return jsonify({"error": "Le test n'a pas pu être terminé : " + (str(error)[:180] or "erreur inconnue")}), 502


# Mission orchestration v1: staged role handoffs with an independent QA gate.
ORCHESTRATION_ROLES = {
    "prince": (
        "PRINCE — analyste de recherche et de veille. Analyse les sources, liens et extraits fournis, "
        "compare les options et distingue faits, hypothèses et informations manquantes. "
        "IMPORTANT : cet appel Groq est en mode texte sans navigateur ni outil de recherche. "
        "Ne prétends jamais avoir effectué une recherche Internet ; indique clairement RECHERCHE WEB NON EXÉCUTÉE "
        "si aucune source externe vérifiable n'est fournie."
    ),
    "mbaye": (
        "MBAYE — développeur principal. Conçoit les changements techniques, les interfaces, les API, "
        "les tests et les étapes d'implémentation. Cet appel ne dispose pas d'un accès direct au système de fichiers "
        "ni d'un outil d'écriture GitHub : fournis un patch ou des instructions vérifiables, sans prétendre avoir modifié le dépôt."
    ),
    "bamba": (
        "BAMBA — ingénieur QA et correction. Analyse les défauts, propose des corrections complètes et prépare "
        "les tests de non-régression. Cet appel ne peut pas exécuter les tests : marque-les NON TESTÉS tant qu'une preuve "
        "d'exécution n'est pas fournie."
    ),
    "frontend": "Développeur frontend senior : HTML, CSS, JavaScript, responsive et accessibilité.",
    "backend": "Développeur backend/API senior : logique serveur, contrats API, validation et erreurs.",
    "security": "Auditeur sécurité : authentification, autorisations, secrets, entrées et données.",
    "ux": "Designer UX/UI : parcours, clarté, états d'erreur, clavier et mobile.",
    "integrations": "Spécialiste intégrations : GitHub, Supabase, Groq, quotas, reprises et cohérence des échanges."
}

def _orchestration_json(text):
    import re
    if not isinstance(text, str):
        return None
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^\`\`\`(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*\`\`\`$", "", cleaned)
    try:
        value = json.loads(cleaned)
        return value if isinstance(value, dict) else None
    except (ValueError, TypeError):
        match = re.search(r"\{[\s\S]*\}", cleaned)
        if not match:
            return None
        try:
            value = json.loads(match.group(0))
            return value if isinstance(value, dict) else None
        except (ValueError, TypeError):
            return None

def _orchestration_call(api_key, model, system_prompt, user_prompt, token_limit, json_mode=False):
    # This orchestration endpoint has no Groq tools registered. Keep the model in
    # text-only mode; execution is performed by the backend integrations, not by
    # imaginary tool calls generated inside this planning/QA request.
    request_body = {
        "model": model,
        "messages": [
            {"role": "system", "content": (
                "MODE TEXTE UNIQUEMENT : aucun outil, aucune fonction et aucun serveur MCP "
                "n'est fourni dans cet appel. N'émets jamais de tool_calls et n'essaie pas "
                "d'appeler browser, python ou une fonction. Réponds directement au format demandé.\n\n"
                + system_prompt
            )},
            {"role": "user", "content": user_prompt}
        ],
        "temperature": 0.2,
        "max_completion_tokens": token_limit,
        "tool_choice": "none"
    }
    if json_mode:
        # Groq JSON mode prevents free-form tool-call output on structured stages.
        request_body["response_format"] = {"type": "json_object"}
    response = requests.post(
        GROQ_CHAT_URL,
        headers={"Authorization": "Bearer " + api_key, "Content-Type": "application/json"},
        json=request_body,
        timeout=75
    )
    try:
        body = response.json()
    except ValueError:
        body = {}
    if response.status_code >= 400:
        error = body.get("error", {}) if isinstance(body, dict) else {}
        detail = error.get("message", "") if isinstance(error, dict) else ""
        raise RuntimeError("Moteur IA indisponible (HTTP " + str(response.status_code) + "). " + str(detail)[:140])
    choices = body.get("choices", []) if isinstance(body, dict) else []
    content = choices[0].get("message", {}).get("content", "") if choices else ""
    if not isinstance(content, str) or not content.strip():
        raise RuntimeError("Le moteur IA a renvoyé une réponse vide.")
    if choices[0].get("finish_reason") == "length":
        raise RuntimeError("Une étape a été tronquée par la limite de génération.")
    return content.strip()

def n8n_service_authenticated():
    """Authenticate a dedicated n8n caller without exposing the admin session."""
    expected = os.getenv("N8N_WEBHOOK_SECRET", "").strip()
    provided = request.headers.get("X-NDIAYE-N8N-TOKEN", "").strip()
    return bool(expected and provided and hmac.compare_digest(provided, expected))

@app.post("/api/agents/request-approval")
@limiter.limit("10 per minute")
def request_sensitive_approval():
    if not admin_user():
        return jsonify({"error": "Session invalide. Reconnectez-vous."}), 401
    payload = request.get_json(silent=True) or {}
    action = payload.get("action", "")
    repository = payload.get("repository", "")
    details = payload.get("details", {})
    allowed = {"merge_pr", "publish", "delete", "spend"}
    if action not in allowed:
        return jsonify({"error": "Action sensible inconnue."}), 400
    if not isinstance(repository, str) or (repository and repository.count("/") != 1):
        return jsonify({"error": "Dépôt invalide."}), 400
    if not isinstance(details, dict):
        return jsonify({"error": "Détails d'approbation invalides."}), 400
    approval_id = str(uuid.uuid4())
    approval_code = uuid.uuid4().hex
    created_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    item = {
        "id": approval_id,
        "code": approval_code,
        "action": action,
        "repository": repository,
        "details": details,
        "status": "pending",
        "created_at": created_at,
        "approved_at": None,
    }
    with APPROVAL_LOCK:
        APPROVAL_STORE[approval_id] = item
    persist = persist_supabase_record("approval_requests", {
        "title": "Approbation " + action,
        "action_type": action,
        "status": "pending",
        "details": json.dumps(details, ensure_ascii=False),
    })
    return jsonify({
        "approval_id": approval_id,
        "approval_code": approval_code,
        "action": action,
        "status": "pending",
        "human_confirmation_required": True,
        "persistence": persist,
    })

@app.post("/api/agents/approve-action")
@limiter.limit("10 per minute")
def approve_sensitive_action():
    if not admin_user():
        return jsonify({"error": "Session invalide. Reconnectez-vous."}), 401
    payload = request.get_json(silent=True) or {}
    approval_id = payload.get("approval_id", "")
    approval_code = payload.get("approval_code", "")
    if not isinstance(approval_id, str) or not isinstance(approval_code, str):
        return jsonify({"error": "Demande d'approbation invalide."}), 400
    with APPROVAL_LOCK:
        item = APPROVAL_STORE.get(approval_id)
        if not item or item["status"] != "pending":
            return jsonify({"error": "Demande introuvable ou déjà traitée."}), 404
        if not hmac.compare_digest(item["code"], approval_code):
            return jsonify({"error": "Code d'approbation invalide."}), 403
        item["status"] = "approved"
        item["approved_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    persist_supabase_record("audit_events", {
        "event_type": "approval.granted",
        "entity_type": "approval",
        "entity_id": approval_id,
        "details": json.dumps({"action": item["action"], "repository": item["repository"]}, ensure_ascii=False),
    })
    return jsonify({
        "approval_id": approval_id,
        "action": item["action"],
        "status": "approved",
        "approved_at": item["approved_at"],
    })


@app.post("/api/agents/orchestrate")
@limiter.limit("10 per minute")
def orchestrate_mission():
    # Browser sessions remain admin-only. n8n receives a separate, revocable
    # secret scoped to this mission endpoint only.
    if not admin_user() and not n8n_service_authenticated():
        return jsonify({"error": "Session invalide. Reconnectez-vous."}), 401
    payload = request.get_json(silent=True) or {}
    mission = payload.get("mission", "")
    if not isinstance(mission, str) or not mission.strip() or len(mission) > 2500:
        return jsonify({"error": "Décrivez une mission de 1 à 2 500 caractères."}), 400
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        return jsonify({"error": "GROQ_API_KEY n'est pas configurée sur Render."}), 503
    model = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b")
    history = []
    run_id = str(uuid.uuid4())
    run_started = time.time()
    stage_metrics = []
    model_calls = 0
    ORCHESTRATION_METRICS["runs"] += 1

    def monitored_orchestration_call(*args, **kwargs):
        nonlocal model_calls
        stage_started = time.time()
        model_calls += 1
        ORCHESTRATION_METRICS["model_calls"] += 1
        try:
            result = _orchestration_call(*args, **kwargs)
            stage_metrics.append({
                "stage": "model_call",
                "duration_ms": int((time.time() - stage_started) * 1000),
                "ok": True,
            })
            return result
        except Exception as error:
            ORCHESTRATION_METRICS["errors"] += 1
            stage_metrics.append({
                "stage": "model_call",
                "duration_ms": int((time.time() - stage_started) * 1000),
                "ok": False,
                "error": str(error)[:180],
            })
            raise

    try:
        # Stage 1 — COO plans the work and selects only supported specialist roles.
        plan_raw = monitored_orchestration_call(
            api_key, model,
            EXECUTION_FIRST_POLICY + " Tu es le COO de NDIAYE AI. Tu transformes une mission en plan exécutable. "
            "Ordonne d'abord les opérations réalisables avec les capacités connectées, puis les validations humaines indispensables. "
            "Réponds uniquement en JSON valide.",
            "MISSION : " + mission.strip() +
            "\nChoisis exactement 2 ou 3 rôles parmi " + ", ".join(ORCHESTRATION_ROLES.keys()) +
            ". Format : {\"objective\":\"...\",\"tasks\":[{\"role\":\"frontend\",\"task\":\"...\"}],\"acceptance_criteria\":[\"...\"]}. "
            "Chaque tâche doit être précise, complémentaire et liée à la mission. N'invente aucune exécution ni donnée.",
            900, json_mode=True
        )
        plan = _orchestration_json(plan_raw)
        tasks = plan.get("tasks") if isinstance(plan, dict) else None
        if not isinstance(tasks, list) or not 2 <= len(tasks) <= 3:
            raise RuntimeError("Le COO n'a pas produit un plan exploitable avec 2 ou 3 spécialistes.")
        normalized_tasks = []
        for task in tasks:
            if not isinstance(task, dict) or task.get("role") not in ORCHESTRATION_ROLES or task.get("role") in [item["role"] for item in normalized_tasks] or not isinstance(task.get("task"), str) or not task["task"].strip():
                raise RuntimeError("Le plan COO contient une tâche ou un rôle invalide.")
            normalized_tasks.append({"role": task["role"], "task": task["task"][:1200]})
        criteria = plan.get("acceptance_criteria", [])
        if not isinstance(criteria, list) or not criteria or not all(isinstance(x, str) for x in criteria):
            raise RuntimeError("Les critères d'acceptation du COO sont absents ou invalides.")
        history.append({"stage": "coo_plan", "status": "completed", "objective": str(plan.get("objective", ""))[:500],
                        "tasks": normalized_tasks, "criteria": criteria[:8]})

        # Stage 2 — Specialists work in sequence and receive the same mission and criteria.
        deliverables = []
        for item in normalized_tasks:
            role = item["role"]
            raw = monitored_orchestration_call(
                api_key, model,
                "Tu es " + ORCHESTRATION_ROLES[role] +
                " Tu es un spécialiste de NDIAYE AI. " + EXECUTION_FIRST_POLICY +
                " Livre un résultat concret, les hypothèses et les risques. "
                "Ne te limite pas à expliquer : exécute ce que le flux courant permet réellement. "
                "Tu ne prétends jamais avoir modifié un dépôt, appelé un service ou exécuté un test sans preuve. Réponds en français.",
                "MISSION : " + mission.strip() + "\nTÂCHE : " + item["task"] +
                "\nCRITÈRES : " + json.dumps(criteria, ensure_ascii=False) +
                "\nFournis un livrable concret et concis (maximum 8 sections et 12 puces), puis risques et vérifications. Évite les répétitions.",
                1100
            )
            deliverables.append({"role": role, "task": item["task"], "deliverable": raw})
            history.append({"stage": "specialist", "role": role, "status": "completed"})

        # Stage 3 — QA is a separate model call and can block the result.
        qa_raw = monitored_orchestration_call(
            api_key, model,
            "Tu es l'auditeur QA indépendant. Tu n'as participé à aucune production. Sois strict. Réponds uniquement en JSON valide.",
            "Évalue cette mission, les critères et les livrables. Détecte contradictions, informations inventées, oublis et critères non couverts. "
            "PASS seulement si tout est couvert sans défaut bloquant ; sinon REWORK. Format : "
            "{\"verdict\":\"PASS ou REWORK\",\"blocking_issues\":[\"...\"],\"major_issues\":[\"...\"],\"minor_issues\":[\"...\"]}. "
            "\nMISSION : " + mission.strip() + "\nCRITÈRES : " + json.dumps(criteria, ensure_ascii=False) +
            "\nLIVRABLES : " + json.dumps(deliverables, ensure_ascii=False),
            1100, json_mode=True
        )
        qa = _orchestration_json(qa_raw)
        if not isinstance(qa, dict) or qa.get("verdict") not in ("PASS", "REWORK"):
            raise RuntimeError("Le QA n'a pas fourni un verdict structuré fiable ; la livraison est bloquée.")
        history.append({"stage": "independent_qa", "status": qa["verdict"].lower()})
        correction = None

        # Stage 4 — One bounded correction cycle. The corrector must return complete replacements.
        if qa["verdict"] != "PASS":
            correction_raw = monitored_orchestration_call(
                api_key, model,
                "Tu es BAMBA, responsable QA et correction de NDIAYE AI. Tu dois corriger les livrables, pas seulement conseiller. "
                "Réponds uniquement en JSON valide avec corrected_deliverables : une liste contenant exactement un objet par rôle, "
                "chaque objet ayant role et deliverable (contenu intégral corrigé). Si tu ne peux pas corriger, retourne une liste vide "
                "et explique unresolved_issues.",
                "MISSION : " + mission.strip() + "\nLIVRABLES INITIAUX : " + json.dumps(deliverables, ensure_ascii=False) +
                "\nDÉFAUTS QA : " + json.dumps(qa, ensure_ascii=False) +
                "\nFormat : {\"summary\":\"...\",\"corrected_deliverables\":[{\"role\":\"frontend\",\"deliverable\":\"...\"}],\"unresolved_issues\":[\"...\"]}. "
                "Ne prétends pas avoir exécuté de tests ou modifié des fichiers.",
                1500, json_mode=True
            )
            correction_data = _orchestration_json(correction_raw)
            replacements = correction_data.get("corrected_deliverables") if isinstance(correction_data, dict) else None
            unresolved = correction_data.get("unresolved_issues", []) if isinstance(correction_data, dict) else []
            replacement_map = {}
            if isinstance(replacements, list):
                for item in replacements:
                    if (isinstance(item, dict) and item.get("role") in ORCHESTRATION_ROLES
                            and isinstance(item.get("deliverable"), str) and len(item["deliverable"].strip()) >= 40
                            and item["role"] not in replacement_map):
                        replacement_map[item["role"]] = item["deliverable"].strip()
            expected_roles = {item["role"] for item in deliverables}
            if (set(replacement_map) != expected_roles or not isinstance(unresolved, list)
                    or any(not isinstance(issue, str) for issue in unresolved) or unresolved):
                correction = {"status": "not_applied", "raw": correction_raw[:2500],
                              "unresolved_issues": unresolved if isinstance(unresolved, list) else ["Rapport de correction invalide."]}
                qa = {"verdict": "REWORK",
                      "blocking_issues": ["Le correcteur n'a pas fourni un remplacement complet et exploitable de chaque livrable."],
                      "major_issues": [], "minor_issues": []}
                history.append({"stage": "correction", "status": "incomplete_blocked"})
            else:
                deliverables = [
                    {"role": item["role"], "task": item["task"], "deliverable": replacement_map[item["role"]]}
                    for item in deliverables
                ]
                correction = {"status": "applied", "summary": str(correction_data.get("summary", ""))[:700]}
                history.append({"stage": "correction", "status": "applied"})
                recheck_raw = monitored_orchestration_call(
                    api_key, model,
                    "Tu es toujours l'auditeur QA indépendant. Vérifie les livrables corrigés, les critères initiaux et les défauts initiaux. "
                    "Réponds uniquement en JSON valide.",
                    "MISSION : " + mission.strip() +
                    "\nCRITÈRES : " + json.dumps(criteria, ensure_ascii=False) +
                    "\nDÉFAUTS INITIAUX : " + json.dumps(qa, ensure_ascii=False) +
                    "\nLIVRABLES CORRIGÉS : " + json.dumps(deliverables, ensure_ascii=False) +
                    "\nFormat : {\"verdict\":\"PASS ou REWORK\",\"blocking_issues\":[\"...\"],\"major_issues\":[\"...\"],\"minor_issues\":[\"...\"]}. "
                    "PASS seulement si chaque défaut est réellement résolu dans les livrables corrigés.",
                    750, json_mode=True
                )
                recheck = _orchestration_json(recheck_raw)
                if isinstance(recheck, dict) and recheck.get("verdict") in ("PASS", "REWORK"):
                    qa = recheck
                    history.append({"stage": "qa_recheck", "status": qa["verdict"].lower()})
                else:
                    qa = {"verdict": "REWORK", "blocking_issues": ["Le contrôle après correction n'a pas fourni de verdict structuré."],
                          "major_issues": [], "minor_issues": []}
                    history.append({"stage": "qa_recheck", "status": "invalid_report"})

        approved = qa.get("verdict") == "PASS" and not qa.get("blocking_issues") and not qa.get("major_issues")
        history.append({"stage": "coo_final_gate", "status": "approved_for_human_review" if approved else "blocked"})
        ORCHESTRATION_METRICS["approved" if approved else "blocked"] += 1
        ORCHESTRATION_METRICS["last_run"] = {
            "run_id": run_id,
            "approved": approved,
            "duration_ms": int((time.time() - run_started) * 1000),
            "model_calls": model_calls,
            "completed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        metrics = {
            "run_id": run_id,
            "duration_ms": int((time.time() - run_started) * 1000),
            "model_calls": model_calls,
            "stage_metrics": stage_metrics,
            "evidence": "Appels Groq et validations réellement exécutés dans cette instance.",
        }
        persist_supabase_record("audit_events", {
            "event_type": "mission.orchestrated",
            "entity_type": "mission_run",
            "entity_id": run_id,
            "details": json.dumps({
                "approved": approved,
                "status": "ready_for_human_review" if approved else "blocked_by_qa",
                "duration_ms": metrics["duration_ms"],
                "model_calls": model_calls,
            }, ensure_ascii=False),
        })
        return jsonify({
            "status": "ready_for_human_review" if approved else "blocked_by_qa",
            "approved": approved,
            "run_id": run_id,
            "metrics": metrics,
            "mission": mission.strip(),
            "plan": plan,
            "deliverables": deliverables,
            "qa": qa,
            "correction": correction,
            "history": history,
            "notice": "Les rôles utilisent le même moteur Groq en appels séquentiels et en mode texte. PRINCE ne peut pas effectuer de recherche Internet dans cette version ; MBAYE ne peut pas écrire directement dans le dépôt depuis cet endpoint ; BAMBA prépare les corrections mais ne peut pas exécuter les tests ici. Ce rapport IA n'est pas une preuve de modification de code ou de test externe. Toute publication reste soumise à validation humaine."
        })
    except (requests.RequestException, RuntimeError, ValueError, TypeError, KeyError) as error:
        app.logger.warning("Mission orchestration failed: %s", str(error)[:240])
        ORCHESTRATION_METRICS["failed"] += 1
        ORCHESTRATION_METRICS["last_run"] = {
            "run_id": run_id,
            "approved": False,
            "failed": True,
            "duration_ms": int((time.time() - run_started) * 1000),
            "model_calls": model_calls,
            "completed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        persist_supabase_record("audit_events", {
            "event_type": "mission.failed",
            "entity_type": "mission_run",
            "entity_id": run_id,
            "details": json.dumps({"duration_ms": int((time.time() - run_started) * 1000), "model_calls": model_calls, "error": str(error)[:180]}, ensure_ascii=False),
        })
        return jsonify({"error": "La mission n'a pas pu être validée : " + (str(error)[:200] or "erreur inconnue"),
                        "run_id": run_id,
                        "metrics": {"duration_ms": int((time.time() - run_started) * 1000), "model_calls": model_calls, "stage_metrics": stage_metrics},
                        "history": history, "status": "failed"}), 502


# GitHub integration: authenticated, read-only foundation. Token stays on Render.
SUPABASE_URL = os.getenv("SUPABASE_URL", "https://rrzqbhmrcbwistqykwyi.supabase.co").rstrip("/")
SUPABASE_PUBLISHABLE_KEY = os.getenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_5z4bXXBvYPKjdairsjNiKQ_M66iJg8T").strip()
GITHUB_API = "https://api.github.com"

def admin_user():
    user = authenticated_user()
    admin_id = os.getenv("NDIAYE_ADMIN_USER_ID", "").strip()
    if not user or not admin_id or user.get("id") != admin_id:
        return None
    return user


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

@app.get("/api/integrations/status")
def integrations_status():
    """Verify provider connectivity without returning credentials or secret values."""
    user = admin_user()
    if not user:
        return jsonify({"error": "Session invalide. Reconnectez-vous."}), 401

    auth_header = request.headers.get("Authorization", "")
    supabase_auth_ok = True  # admin_user() already verified the Supabase Auth session.
    supabase_database_ok = False
    supabase_detail = "Session Supabase valide."
    try:
        db_check = requests.get(
            SUPABASE_URL + "/rest/v1/profiles",
            headers={
                "apikey": SUPABASE_PUBLISHABLE_KEY,
                "Authorization": auth_header,
                "Accept": "application/json",
            },
            params={"select": "id", "id": "eq." + user["id"], "limit": "1"},
            timeout=10,
        )
        supabase_database_ok = db_check.status_code == 200
        if not supabase_database_ok:
            supabase_detail = "Authentification valide, mais accès Data API refusé (HTTP " + str(db_check.status_code) + ")."
        else:
            supabase_detail = "Authentification et lecture de la base Supabase validées."
    except requests.RequestException:
        supabase_detail = "Supabase Auth répond, mais la Data API est inaccessible."

    render_key = os.getenv("RENDER_API_KEY", "").strip()
    render_ok = False
    render_detail = "RENDER_API_KEY manquante sur Render."
    if render_key:
        try:
            render_check = requests.get(
                "https://api.render.com/v1/services/srv-dcgrj6dbedkc73cajpmg",
                headers={"Authorization": "Bearer " + render_key, "Accept": "application/json"},
                timeout=10,
            )
            render_ok = render_check.status_code == 200
            render_detail = "API Render authentifiée." if render_ok else "API Render a refusé l'accès (HTTP " + str(render_check.status_code) + ")."
        except requests.RequestException:
            render_detail = "API Render configurée, mais impossible à joindre."

    return jsonify({
        "supabase": {
            "auth": supabase_auth_ok,
            "database": supabase_database_ok,
            "connected": supabase_auth_ok and supabase_database_ok,
            "detail": supabase_detail,
        },
        "render": {
            "configured": bool(render_key),
            "connected": render_ok,
            "detail": render_detail,
        },
    })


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
    if not admin_user():
        return jsonify({"error": "Session invalide. Reconnectez-vous."}), 401
    headers = github_headers()
    if not headers:
        return jsonify({
            "connected": False,
            "message": "GITHUB_TOKEN manquante dans les variables Render."
        }), 503
    try:
        check = requests.get(GITHUB_API + "/user", headers=headers, timeout=12)
        if check.status_code == 401:
            return jsonify({"connected": False, "message": "Le jeton GitHub est invalide ou expiré."}), 502
        if check.status_code >= 400:
            return jsonify({"connected": False, "message": "GitHub refuse l'authentification (HTTP " + str(check.status_code) + "). Vérifiez le jeton et ses autorisations."}), 502
        account = check.json() if check.content else {}
        scopes = check.headers.get("X-OAuth-Scopes", "")
        return jsonify({
            "connected": True,
            "login": account.get("login", ""),
            "mode": "authenticated",
            "scopes": scopes,
            "message": "Jeton GitHub authentifié. Les droits de lecture et d'écriture sont contrôlés sur chaque opération."
        })
    except (requests.RequestException, ValueError):
        return jsonify({"connected": False, "message": "Impossible de vérifier le jeton auprès de GitHub."}), 502

@app.get("/api/github/repos")
def github_repositories():
    if not admin_user():
        return jsonify({"error": "Session invalide. Reconnectez-vous."}), 401
    headers = github_headers()
    if not headers:
        return jsonify({"error": "Connexion GitHub non configurée. Ajoutez GITHUB_TOKEN dans Render."}), 503
    try:
        repos = []
        page = 1
        truncated = False
        while page <= 5:
            result = requests.get(
                GITHUB_API + "/user/repos",
                headers=headers,
                params={"sort": "updated", "per_page": 100, "page": page, "affiliation": "owner,collaborator"},
                timeout=15,
            )
            if result.status_code == 401:
                return jsonify({"error": "Le jeton GitHub est invalide ou expiré."}), 502
            if result.status_code >= 400:
                return jsonify({"error": "GitHub refuse la liste des dépôts (HTTP " + str(result.status_code) + "). Vérifiez les autorisations du jeton."}), 502
            batch = result.json()
            if not isinstance(batch, list):
                return jsonify({"error": "GitHub a renvoyé une liste de dépôts invalide."}), 502
            repos.extend([{
                "full_name": item.get("full_name"),
                "private": item.get("private"),
                "default_branch": item.get("default_branch"),
                "html_url": item.get("html_url"),
                "updated_at": item.get("updated_at"),
                "description": item.get("description"),
                "language": item.get("language"),
            } for item in batch])
            if len(batch) < 100:
                break
            page += 1
        if len(repos) >= 500:
            truncated = True
        return jsonify({"repositories": repos, "count": len(repos), "truncated": truncated})
    except (requests.RequestException, ValueError):
        return jsonify({"error": "Impossible de joindre GitHub pour le moment."}), 502

@app.get("/api/github/file")
def github_read_file():
    if not admin_user():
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

# Agent execution v1: prepare reviewable website files, then save to an isolated branch.
def github_repo_accessible(headers, repository):
    try:
        response = requests.get(GITHUB_API + "/repos/" + repository, headers=headers, timeout=15)
        return response.json() if response.status_code == 200 else None
    except requests.RequestException:
        return None

def validate_website_files(files):
    """Structural checks that can be proven without a browser or external service."""
    if not isinstance(files, dict):
        return {"passed": False, "blocking": ["Le jeu de fichiers est invalide."], "major": [], "minor": []}

    expected = {"index.html", "style.css", "app.js"}
    missing = sorted(expected - set(files))
    if missing:
        return {"passed": False, "blocking": ["Fichiers requis absents : " + ", ".join(missing) + "."], "major": [], "minor": []}

    html = files["index.html"]
    css = files["style.css"]
    js = files["app.js"]
    blocking = []
    major = []
    minor = []
    import re

    lower_html = html.lower()
    if "<!doctype html>" not in lower_html:
        major.append("index.html ne déclare pas explicitement <!DOCTYPE html>.")
    if "<html" not in lower_html or "<head" not in lower_html or "<body" not in lower_html:
        blocking.append("index.html ne contient pas une structure HTML complète.")
    if 'href="style.css"' not in lower_html and "href='./style.css'" not in lower_html and "href='style.css'" not in lower_html:
        blocking.append("index.html ne charge pas style.css.")
    if 'src="app.js"' not in lower_html and "src='./app.js'" not in lower_html and "src='app.js'" not in lower_html:
        blocking.append("index.html ne charge pas app.js.")
    if re.search(r"<script\b(?![^>]*\bsrc\s*=)[^>]*>", lower_html):
        major.append("index.html contient du JavaScript inline ; il doit rester dans app.js.")
    if re.search(r"\sstyle\s*=", lower_html):
        minor.append("index.html contient du style inline ; les styles doivent rester dans style.css.")

    ids = set(re.findall(r'\bid\s*=\s*["\']([^"\']+)["\']', lower_html, flags=re.IGNORECASE))
    hash_links = set(re.findall(r'href\s*=\s*["\']#([^"\']+)["\']', lower_html, flags=re.IGNORECASE))
    for anchor in sorted(hash_links - ids):
        major.append("Lien interne cassé vers #" + anchor + ".")

    js_ids = set(re.findall(r'(?:getElementById\(["\']([^"\']+)["\']|querySelector\(["\']#([^"\']+)["\'])', js))
    referenced_ids = set()
    for direct, selector in js_ids:
        referenced_ids.add(direct or selector)
    for missing_id in sorted(referenced_ids - ids):
        major.append("app.js référence l'identifiant absent #" + missing_id + ".")

    if len(css) < 40 or "{" not in css or "}" not in css:
        blocking.append("style.css est incomplet ou ne contient aucune règle CSS valide.")
    if "@media" not in css.lower():
        major.append("style.css ne contient pas de règle responsive @media.")
    if len(js) < 40 or "document." not in js and "window." not in js:
        blocking.append("app.js est incomplet ou ne contient pas de logique navigateur.")
    if re.search(r"\beval\s*\(", js):
        blocking.append("app.js utilise eval(), API dangereuse et interdite.")
    if re.search(r"(?:AKIA[0-Z0-9]{16}|(?:api[_-]?key|token|password)\s*[=:]\s*[\"'][^\"']{12,})", js, flags=re.IGNORECASE):
        blocking.append("app.js semble contenir un secret ou identifiant sensible.")

    return {
        "passed": not blocking and not major,
        "blocking": blocking,
        "major": major,
        "minor": minor,
        "checked": ["three_files", "html_structure", "local_assets", "html_ids", "responsive_css", "javascript_safety"],
    }

@app.post("/api/agents/generate-website")
@limiter.limit("5 per minute")
def generate_website_proposal():
    if not admin_user():
        return jsonify({"error": "Session invalide. Reconnectez-vous."}), 401
    payload = request.get_json(silent=True) or {}
    task, repository = payload.get("task", ""), payload.get("repository", "")
    if not isinstance(task, str) or not task.strip() or len(task) > 2500:
        return jsonify({"error": "Décrivez une mission de 1 à 2 500 caractères."}), 400
    if not isinstance(repository, str) or repository.count("/") != 1 or len(repository) > 200:
        return jsonify({"error": "Choisissez un dépôt GitHub valide."}), 400
    headers = github_headers()
    if not headers:
        return jsonify({"error": "GITHUB_TOKEN absent sur Render. Configurez-le avant d'exécuter une mission."}), 503
    repo_info = github_repo_accessible(headers, repository)
    if not repo_info:
        return jsonify({"error": "Le dépôt est inaccessible avec le jeton GitHub configuré."}), 403
    groq_key = os.getenv("GROQ_API_KEY")
    if not groq_key:
        return jsonify({"error": "GROQ_API_KEY n'est pas configurée sur Render."}), 503
    existing = {}
    for filename in ("index.html", "style.css", "app.js"):
        try:
            current = requests.get(GITHUB_API + "/repos/" + repository + "/contents/" + filename,
                headers=headers, params={"ref": repo_info.get("default_branch", "main")}, timeout=12)
            if current.status_code == 200:
                import base64
                existing[filename] = base64.b64decode(current.json().get("content", "")).decode("utf-8", errors="replace")[:2200]
        except (requests.RequestException, ValueError):
            pass
    # Générer chaque fichier dans un appel séparé évite qu'un gros JSON unique soit tronqué.
    file_specs = {
        "index.html": {
            "role": "HTML",
            "instruction": "Produis un document HTML5 complet et valide. Mets les liens vers style.css et app.js (defer). Construis toute la structure de page, les sections, navigation, contenus, formulaires et boutons nécessaires. Ne mets aucun CSS ou JavaScript inline sauf le lien script.",
            "existing_key": "index.html"
        },
        "style.css": {
            "role": "CSS",
            "instruction": "Produis une feuille CSS complète, autonome et cohérente avec le HTML demandé : design professionnel, responsive mobile/tablette/ordinateur, états hover/focus, accessibilité, mise en page et animations légères. N'utilise aucun framework.",
            "existing_key": "style.css"
        },
        "app.js": {
            "role": "JavaScript",
            "instruction": "Produis un JavaScript complet, sans dépendance, qui rend fonctionnels les éléments et interactions du HTML : menu mobile, formulaires avec validation, boutons, navigation et interactions pertinentes. Évite les erreurs si un élément facultatif est absent. Utilise addEventListener et vérifie les sélecteurs.",
            "existing_key": "app.js"
        }
    }
    generated_files = {}
    summaries = []
    try:
        # Chaque spécialiste livre directement son fichier : pas de JSON imposé au modèle.
        # Cela évite l'erreur Groq HTTP 400 liée au mode JSON.
        file_specs = {
            "index.html": {
                "role": "Architecte HTML et intégrateur",
                "instruction": "Construis une page HTML5 complète, sémantique et accessible. Prévois les bonnes zones, titres, navigation, contenu, formulaires si utiles, métadonnées SEO et liens vers style.css et app.js. Le HTML doit être utilisable immédiatement."
            },
            "style.css": {
                "role": "Designer UX/UI et intégrateur CSS",
                "instruction": "Crée une feuille CSS complète et soignée, cohérente avec le HTML. Priorité à une finition professionnelle, responsive mobile/tablette/ordinateur, accessibilité, états hover/focus, variables CSS et animations sobres. Aucun framework externe."
            },
            "app.js": {
                "role": "Développeur JavaScript",
                "instruction": "Crée un JavaScript complet sans dépendance. Implémente les interactions réellement présentes dans le HTML : menu mobile, formulaires et validations, boutons, navigation et interactions utiles. Protège les sélecteurs facultatifs et évite les erreurs à l'exécution."
            }
        }
        for filename, spec in file_specs.items():
            previous = existing.get(filename, "")
            prompt = (
                "MISSION DU SITE : " + task.strip() + "\n"
                "DÉPÔT : " + repository + "\n"
                "TON RÔLE : " + spec["role"] + "\n"
                + spec["instruction"] + "\n"
                + "Coordonne implicitement ton travail avec les deux autres spécialistes : mêmes noms de classes, IDs, liens et composants. "
                + "Ne fabrique pas de coordonnées, prix, avis, témoignages ou informations absentes. "
                + "Conserve les éléments utiles du fichier existant et améliore-les. "
                + "Réponds UNIQUEMENT par le contenu intégral du fichier demandé. "
                + "Pas de JSON, pas de Markdown, pas de balises de code, pas d'explication.\n"
                + "FICHIER EXISTANT (peut être vide) :\n" + previous[:1200]
            )
            response = requests.post(
                GROQ_CHAT_URL,
                headers={"Authorization": "Bearer " + groq_key, "Content-Type": "application/json"},
                json={
                    "model": os.getenv("GROQ_MODEL", "openai/gpt-oss-20b"),
                    "messages": [
                        {"role": "system", "content": "Tu es un spécialiste senior de production web. Tu livres un fichier complet, propre et directement exploitable. Respecte strictement le format demandé."},
                        {"role": "user", "content": prompt}
                    ],
                    "temperature": 0.2,
                    "max_completion_tokens": 6000
                },
                timeout=100
            )
            try:
                body = response.json()
            except ValueError:
                body = {}
            if response.status_code >= 400:
                provider_error = body.get("error", {}) if isinstance(body, dict) else {}
                provider_message = provider_error.get("message", "") if isinstance(provider_error, dict) else ""
                app.logger.warning("Groq %s generation HTTP %s: %s", filename, response.status_code, str(provider_message)[:240])
                if response.status_code == 429:
                    raise RuntimeError("Limite Groq atteinte pendant la création de " + filename + " (HTTP 429). Attendez le renouvellement du quota.")
                if response.status_code in (401, 403):
                    raise RuntimeError("Groq refuse la clé API ou son accès (HTTP " + str(response.status_code) + "). Vérifiez GROQ_API_KEY sur Render.")
                raise RuntimeError("Groq a refusé " + filename + " (HTTP " + str(response.status_code) + "). " + (str(provider_message)[:180] or "Vérifiez les limites du compte."))
            choices = body.get("choices", []) if isinstance(body, dict) else []
            choice = choices[0] if choices else {}
            message = choice.get("message", {}) if isinstance(choice, dict) else {}
            content = message.get("content", "") if isinstance(message, dict) else ""
            if not isinstance(content, str) or not content.strip():
                raise ValueError("Le spécialiste " + spec["role"] + " a renvoyé une réponse vide pour " + filename + ".")
            if choice.get("finish_reason") == "length":
                raise ValueError("Le fichier " + filename + " a été coupé par la limite de génération. Aucun résultat incomplet n'a été accepté.")
            content = content.strip()
            if content.startswith("```"):
                content = content.split("\n", 1)[-1]
                if content.endswith("```"):
                    content = content[:-3].strip()
            if len(content) < 80 or len(content) > 60000:
                raise ValueError("Le fichier " + filename + " est vide, trop court ou trop volumineux.")
            if filename == "index.html" and ("<html" not in content.lower() or "<body" not in content.lower()):
                raise ValueError("Le fichier index.html ne contient pas une page HTML complète.")
            if filename == "style.css" and "{" not in content:
                raise ValueError("Le fichier style.css ne contient pas de règles CSS.")
            if filename == "app.js" and not any(token in content for token in ("addEventListener", "querySelector", "document.")):
                raise ValueError("Le fichier app.js ne semble pas contenir de logique JavaScript.")
            generated_files[filename] = content
            summaries.append(spec["role"] + " : " + filename + " produit et contrôlé")

        if set(generated_files) != set(file_specs):
            raise ValueError("Les trois spécialistes n'ont pas livré tous les fichiers. Aucun résultat partiel n'a été transmis.")

        structural_qa = validate_website_files(generated_files)
        if not structural_qa["passed"]:
            raise ValueError("Validation structurelle bloquante : " + " ".join(structural_qa["blocking"] + structural_qa["major"]))

        # Le Directeur IA supervise les agents, corrige les livrables et relance le contrôle.
        qa_verdict = ""
        correction_rounds = 0
        for correction_rounds in range(3):
            qa_prompt = (
                "Tu es le DIRECTEUR IA et auditeur QA de NDIAYE AI. Tu supervises trois spécialistes. "
                "Examine les livrables et vérifie : conformité à la mission, qualité professionnelle, "
                "cohérence HTML/CSS/JS, liens vers les fichiers, sélecteurs utilisés, responsive, accessibilité, "
                "sécurité basique, erreurs manifestes et absence d'informations inventées. "
                "Sois exigeant mais proportionné. Si tout est correct, réponds exactement VALIDÉ. "
                "Sinon, réponds avec une ou plusieurs lignes au format exact : "
                "À_CORRIGER | nom_du_fichier | correction précise à effectuer. "
                "N'invente pas de fichier. Limite-toi aux défauts concrets et bloquants.\n\n"
                "MISSION : " + task.strip()[:900] + "\n\n"
                "HTML :\n" + generated_files["index.html"][:5500] + "\n\n"
                "CSS :\n" + generated_files["style.css"][:5500] + "\n\n"
                "JAVASCRIPT :\n" + generated_files["app.js"][:5500]
            )
            qa_response = requests.post(
                GROQ_CHAT_URL,
                headers={"Authorization": "Bearer " + groq_key, "Content-Type": "application/json"},
                json={
                    "model": os.getenv("GROQ_MODEL", "openai/gpt-oss-20b"),
                    "messages": [
                        {"role": "system", "content": "Tu es le Directeur IA, expert senior en architecture web et assurance qualité. Tu dois décider si les fichiers peuvent être livrés ou exiger une correction ciblée."},
                        {"role": "user", "content": qa_prompt}
                    ],
                    "temperature": 0,
                    "max_completion_tokens": 350
                },
                timeout=100
            )
            try:
                qa_body = qa_response.json()
            except ValueError:
                qa_body = {}
            if qa_response.status_code >= 400:
                raise RuntimeError("Le Directeur IA n'a pas pu effectuer le contrôle qualité (HTTP " + str(qa_response.status_code) + ").")
            qa_choices = qa_body.get("choices", [])
            qa_message = qa_choices[0].get("message", {}) if qa_choices else {}
            qa_verdict = qa_message.get("content", "").strip() if isinstance(qa_message, dict) else ""
            if qa_verdict.upper().startswith("VALIDÉ"):
                break
            if not qa_verdict or "À_CORRIGER" not in qa_verdict.upper():
                raise ValueError("Le Directeur IA n'a pas donné de verdict exploitable. Aucun fichier n'a été livré.")
            if correction_rounds >= 2:
                raise ValueError("Le Directeur IA a demandé des corrections, mais les contrôles successifs ne sont pas encore satisfaisants : " + qa_verdict[:240])
            correction_targets = []
            for line in qa_verdict.splitlines():
                upper_line = line.upper()
                for candidate in ("index.html", "style.css", "app.js"):
                    if candidate in upper_line and candidate not in correction_targets:
                        correction_targets.append(candidate)
            if not correction_targets:
                raise ValueError("Le Directeur IA a détecté un défaut sans identifier le fichier à corriger : " + qa_verdict[:220])
            for filename in correction_targets:
                repair_prompt = (
                    "Tu es le spécialiste responsable de " + filename + ". Le Directeur IA a audité ton travail et exige une correction.\n"
                    "MISSION INITIALE : " + task.strip()[:900] + "\n"
                    "RAPPORT DU DIRECTEUR :\n" + qa_verdict[:900] + "\n"
                    "FICHIER ACTUEL :\n" + generated_files[filename][:9000] + "\n"
                    "AUTRES FICHIERS POUR LA COHÉRENCE :\n"
                    + ("HTML :\n" + generated_files["index.html"][:2200] + "\n" if filename != "index.html" else "")
                    + ("CSS :\n" + generated_files["style.css"][:2200] + "\n" if filename != "style.css" else "")
                    + ("JS :\n" + generated_files["app.js"][:2200] + "\n" if filename != "app.js" else "")
                    + "Corrige précisément les défauts signalés, conserve les parties correctes et renvoie le fichier intégral uniquement. Pas de JSON, pas de Markdown, pas d'explication."
                )
                repair_response = requests.post(
                    GROQ_CHAT_URL,
                    headers={"Authorization": "Bearer " + groq_key, "Content-Type": "application/json"},
                    json={
                        "model": os.getenv("GROQ_MODEL", "openai/gpt-oss-20b"),
                        "messages": [
                            {"role": "system", "content": "Tu es un développeur senior chargé de corriger un livrable après audit du Directeur IA. Livre un fichier complet."},
                            {"role": "user", "content": repair_prompt}
                        ],
                        "temperature": 0.1,
                        "max_completion_tokens": 6000
                    },
                    timeout=100
                )
                try:
                    repair_body = repair_response.json()
                except ValueError:
                    repair_body = {}
                if repair_response.status_code >= 400:
                    raise RuntimeError("Le spécialiste n'a pas pu corriger " + filename + " (HTTP " + str(repair_response.status_code) + ").")
                repair_choices = repair_body.get("choices", [])
                repair_choice = repair_choices[0] if repair_choices else {}
                repair_message = repair_choice.get("message", {}) if isinstance(repair_choice, dict) else {}
                repaired = repair_message.get("content", "") if isinstance(repair_message, dict) else ""
                if not isinstance(repaired, str) or len(repaired.strip()) < 80 or repair_choice.get("finish_reason") == "length":
                    raise ValueError("La correction de " + filename + " est vide ou incomplète. Le Directeur IA bloque la livraison.")
                repaired = repaired.strip()
                if repaired.startswith(chr(96) * 3):
                    repaired = repaired.split("\n", 1)[-1]
                    if repaired.endswith(chr(96) * 3):
                        repaired = repaired[:-3].strip()
                if filename == "index.html" and ("<html" not in repaired.lower() or "<body" not in repaired.lower()):
                    raise ValueError("La correction HTML ne contient pas un document complet.")
                if filename == "style.css" and "{" not in repaired:
                    raise ValueError("La correction CSS est invalide.")
                if filename == "app.js" and not any(token in repaired for token in ("addEventListener", "querySelector", "document.")):
                    raise ValueError("La correction JavaScript est invalide.")
                generated_files[filename] = repaired
                summaries.append("Directeur IA : correction de " + filename + " demandée et appliquée")
        else:
            raise ValueError("Le Directeur IA n'a pas validé les livrables après deux cycles de correction.")
        if not qa_verdict.upper().startswith("VALIDÉ"):
            raise ValueError("Le Directeur IA bloque la livraison : " + qa_verdict[:240])
        summaries.append("Directeur IA : contrôle final validé après " + str(correction_rounds) + " cycle(s) de revue")
        return jsonify({
            "summary": "Le Directeur IA a supervisé les trois spécialistes, contrôlé les livrables et demandé des corrections si nécessaire : " + "; ".join(summaries) + ".",
            "agents": [
                {"name": "Architecte HTML", "work": "Structure, accessibilité et intégration HTML."},
                {"name": "Designer UX/UI CSS", "work": "Design responsive et cohérence visuelle."},
                {"name": "Développeur JavaScript", "work": "Interactions et comportements."},
                {"name": "Directeur IA", "work": "Supervision, audit, corrections ciblées et validation finale des livrables."}
            ],
            "files": [{"path": name, "content": generated_files[name]} for name in ("index.html", "style.css", "app.js")],
            "repository": repository,
            "base_branch": repo_info.get("default_branch", "main")
        })
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError, RuntimeError) as error:
        app.logger.warning("Website proposal generation failed: %s", str(error)[:300])
        return jsonify({"error":str(error) or "La génération a échoué. Réessayez."}), 502

@app.post("/api/agents/commit-proposal")
def commit_website_proposal():
    if not admin_user():
        return jsonify({"error":"Session invalide. Reconnectez-vous."}), 401
    payload = request.get_json(silent=True) or {}
    repository, base_branch, files = payload.get("repository",""), payload.get("base_branch",""), payload.get("files",[])
    if not isinstance(repository,str) or repository.count("/") != 1 or not isinstance(base_branch,str) or not base_branch:
        return jsonify({"error":"Dépôt ou branche de base invalide."}), 400
    allowed = {"index.html","style.css","app.js"}
    normalized = {}
    if not isinstance(files,list) or len(files) != 3:
        return jsonify({"error":"La proposition doit contenir exactement trois fichiers."}), 400
    for item in files:
        if not isinstance(item,dict) or item.get("path") not in allowed or not isinstance(item.get("content"),str) or len(item["content"]) > 60000:
            return jsonify({"error":"Un fichier de la proposition est invalide."}), 400
        normalized[item["path"]] = item["content"]
    if set(normalized) != allowed:
        return jsonify({"error":"Les trois fichiers attendus sont requis."}), 400
    structural_qa = validate_website_files(normalized)
    if not structural_qa["passed"]:
        return jsonify({
            "error": "Les fichiers n'ont pas passé les contrôles structurels.",
            "qa": structural_qa,
        }), 400
    headers = github_headers()
    if not headers:
        return jsonify({"error":"GITHUB_TOKEN absent sur Render."}), 503
    repo_info = github_repo_accessible(headers, repository)
    if not repo_info or repo_info.get("default_branch") != base_branch:
        return jsonify({"error":"Le dépôt ou sa branche principale a changé. Rechargez la proposition."}), 409
    try:
        base = requests.get(GITHUB_API + "/repos/" + repository + "/git/ref/heads/" + requests.utils.quote(base_branch, safe=""), headers=headers, timeout=15)
        if base.status_code != 200:
            return jsonify({"error":"Impossible de lire la branche principale du dépôt."}), 502
        import time, base64
        branch = "ndiaye-ai/mission-" + str(int(time.time()))
        created = requests.post(GITHUB_API + "/repos/" + repository + "/git/refs", headers=headers,
            json={"ref":"refs/heads/" + branch,"sha":base.json()["object"]["sha"]}, timeout=20)
        if created.status_code >= 400:
            try:
                github_error = created.json()
            except ValueError:
                github_error = {}
            detail = str(github_error.get("message") or created.text or "Réponse GitHub inconnue")[:350]
            app.logger.warning("GitHub branch creation failed: HTTP %s - %s", created.status_code, detail)
            return jsonify({"error":"GitHub refuse la création de branche (HTTP " + str(created.status_code) + ") : " + detail}), 502
        for filename in ("index.html","style.css","app.js"):
            url = GITHUB_API + "/repos/" + repository + "/contents/" + filename
            current = requests.get(url, headers=headers, params={"ref":branch}, timeout=15)
            data = {"message":"NDIAYE AI: préparer " + filename,
                "content":base64.b64encode(normalized[filename].encode("utf-8")).decode("ascii"),"branch":branch}
            if current.status_code == 200:
                data["sha"] = current.json()["sha"]
            elif current.status_code != 404:
                return jsonify({"error":"Lecture impossible de " + filename + " sur la branche isolée."}), 502
            written = requests.put(url, headers=headers, json=data, timeout=25)
            if written.status_code >= 400:
                app.logger.warning("GitHub write failed for %s: HTTP %s", filename, written.status_code)
                return jsonify({"error":"GitHub n'a pas pu enregistrer " + filename + " sur la branche isolée."}), 502
        return jsonify({"status":"branch_created","repository":repository,"branch":branch,"base_branch":base_branch,
            "compare_url":"https://github.com/" + repository + "/compare/" + base_branch + "..." + branch,
            "message":"Fichiers enregistrés sur une branche isolée. Rien n'a été fusionné ni publié."})
    except requests.RequestException:
        return jsonify({"error":"Connexion GitHub interrompue pendant l'enregistrement. Vérifiez la branche avant de recommencer."}), 502

@app.post("/api/agents/open-draft-pr")
def open_draft_pull_request():
    if not admin_user():
        return jsonify({"error":"Session invalide. Reconnectez-vous."}), 401
    payload = request.get_json(silent=True) or {}
    repository, branch, base_branch = payload.get("repository",""), payload.get("branch",""), payload.get("base_branch","")
    if not isinstance(repository,str) or repository.count("/") != 1 or not isinstance(branch,str) or not branch.startswith("ndiaye-ai/mission-") or not isinstance(base_branch,str) or not base_branch:
        return jsonify({"error":"Branche ou dépôt invalide."}), 400
    headers = github_headers()
    if not headers:
        return jsonify({"error":"GITHUB_TOKEN absent sur Render."}), 503
    if not github_repo_accessible(headers, repository):
        return jsonify({"error":"Dépôt inaccessible."}), 403
    try:
        result = requests.post(GITHUB_API + "/repos/" + repository + "/pulls", headers=headers,
            json={"title":"Proposition NDIAYE AI — amélioration du site","head":branch,"base":base_branch,
                "body":"Proposition préparée par les agents NDIAYE AI. Vérifiez les changements et les tests avant toute fusion. Aucune fusion ni publication automatique.","draft":True}, timeout=20)
        body = result.json()
        if result.status_code >= 400:
            return jsonify({"error":"GitHub n'a pas pu ouvrir la demande de revue. Vérifiez si une PR existe déjà."}), 502
        return jsonify({"status":"draft_pr_created","url":body.get("html_url"),"number":body.get("number")})
    except requests.RequestException:
        return jsonify({"error":"Impossible de contacter GitHub pour ouvrir la demande de revue."}), 502

@app.post("/api/agents/merge-draft-pr")
@limiter.limit("5 per minute")
def merge_draft_pull_request():
    if not admin_user():
        return jsonify({"error": "Session invalide. Reconnectez-vous."}), 401
    payload = request.get_json(silent=True) or {}
    repository = payload.get("repository", "")
    pull_number = payload.get("pull_number")
    approval_id = payload.get("approval_id", "")
    approval_code = payload.get("approval_code", "")
    if not isinstance(repository, str) or repository.count("/") != 1:
        return jsonify({"error": "Dépôt invalide."}), 400
    if not isinstance(pull_number, int) or pull_number < 1:
        return jsonify({"error": "Numéro de pull request invalide."}), 400
    with APPROVAL_LOCK:
        approval = APPROVAL_STORE.get(approval_id) if isinstance(approval_id, str) else None
        approved = (
            approval is not None
            and approval["status"] == "approved"
            and approval["action"] == "merge_pr"
            and approval["repository"] == repository
            and isinstance(approval_code, str)
            and hmac.compare_digest(approval["code"], approval_code)
            and approval["details"].get("pull_number") == pull_number
        )
    if not approved:
        return jsonify({"error": "Fusion refusée : approbation humaine valide et correspondante requise."}), 403
    headers = github_headers()
    if not headers:
        return jsonify({"error": "GITHUB_TOKEN absent sur Render."}), 503
    try:
        response = requests.put(
            GITHUB_API + "/repos/" + repository + "/pulls/" + str(pull_number) + "/merge",
            headers=headers,
            json={"merge_method": "squash"},
            timeout=20,
        )
        body = response.json() if response.content else {}
        if response.status_code >= 400:
            detail = body.get("message", "") if isinstance(body, dict) else ""
            app.logger.warning("GitHub merge rejected for %s#%s: HTTP %s", repository, pull_number, response.status_code)
            return jsonify({"error": "GitHub a refusé la fusion (HTTP " + str(response.status_code) + "). " + str(detail)[:180]}), 502
        persist_supabase_record("audit_events", {
            "event_type": "github.pr.merged",
            "entity_type": "pull_request",
            "entity_id": str(pull_number),
            "details": json.dumps({"repository": repository, "approval_id": approval_id, "sha": body.get("sha") if isinstance(body, dict) else None}, ensure_ascii=False),
        })
        return jsonify({
            "status": "merged",
            "repository": repository,
            "pull_number": pull_number,
            "sha": body.get("sha") if isinstance(body, dict) else None,
            "message": "Fusion squash exécutée avec approbation humaine vérifiée.",
        })
    except requests.RequestException:
        return jsonify({"error": "Impossible de joindre GitHub pendant la fusion."}), 502


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "10000")))
