# NDIAYE AI

Centre de commande NDIAYE AI : interface web, API Flask, rôles IA spécialisés, génération de propositions web et intégrations supervisées.

## Documentation
- [Plan de développement](DEVELOPMENT_ROADMAP.md)
- [Modèle opérationnel de l'équipe](TEAM_OPERATING_MODEL.md)

## Architecture actuelle
- Frontend : `index.html`, `style.css`, `app.js`.
- Backend : API Flask dans `app.py`, hébergée sur Render.
- Moteur IA : Groq via une clé conservée côté serveur.
- GitHub : lecture du dépôt, propositions sur branche isolée et PR brouillon.
- Tests : `pytest` et workflows GitHub Actions.

Les rôles spécialisés sont actuellement orchestrés par le backend avec des appels au même moteur IA ; ils ne constituent pas encore des agents autonomes indépendants. Les notes générées par le modèle ne remplacent pas les tests réels.

## Sécurité et publication
- Les clés API doivent rester dans les variables d'environnement du backend, jamais dans le frontend.
- La génération prépare des propositions ; l'écriture GitHub se fait sur une branche isolée.
- La fusion, la publication, la suppression, les dépenses et les changements sensibles nécessitent une validation humaine.
- Un contrôle non exécuté doit rester marqué **NON TESTÉ**.

## Déploiement
- Frontend GitHub Pages : https://ameth9ndiaye535-a11y.github.io/ndiaye-ai/
- API Render : https://ndiaye-ai-api.onrender.com
- Dépôt : https://github.com/ameth9ndiaye535-a11y/ndiaye-ai

Consulter le [plan de développement](DEVELOPMENT_ROADMAP.md) pour les phases, critères d'acceptation et priorités.
