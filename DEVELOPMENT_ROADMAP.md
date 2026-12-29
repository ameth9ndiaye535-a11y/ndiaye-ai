# NDIAYE AI — Plan de développement

> Document de pilotage du produit. Les statuts ne sont mis à jour qu'après preuve dans le dépôt, les tests ou les services connectés.

## Vision

Faire de NDIAYE AI un atelier numérique piloté par un COO : une mission est cadrée, répartie entre spécialistes, produite, relue par des pairs, contrôlée par un QA indépendant, corrigée puis livrée avec des preuves. Les rôles IA actuels sont des appels au même moteur Groq avec des consignes spécialisées ; ils ne sont pas présentés comme des agents autonomes indépendants.

## Architecture cible

1. **COO / directeur des opérations** — accepte la mission, fixe les critères de livraison et bloque une livraison non conforme.
2. **Chef de projet** — découpe le travail, ordonne les tâches, suit les dépendances et risques.
3. **Spécialistes** — frontend, backend/API, UX/UI, sécurité, Supabase, GitHub, moteur IA/Groq, QA, SEO, marketing et métier selon la mission.
4. **Revue croisée** — les spécialistes vérifient les interfaces entre leurs livrables.
5. **QA indépendant** — exécute les contrôles et consigne PASS / FAIL / NON TESTÉ.
6. **Correcteur** — traite chaque défaut et relance les contrôles concernés.
7. **COO final** — vérifie les preuves, les critères d'acceptation et les validations humaines restantes.

## Feuille de route et état vérifiable

| Phase | Objectif | Critère de sortie | État |
|---|---|---|---|
| 1. Stabilisation | Authentification, limites, erreurs JSON, tests backend et CI | Tests backend et workflow de contrôles verts | **Base validée** — dernière exécution connue verte sur le commit `0068e0c`; à revalider après toute modification |
| 2. Orchestration | Pipeline COO → chef de projet → spécialistes → revue → QA → correction → COO | Une mission de test produit des étapes, statuts, preuves, métriques et rapports structurés ; échec QA bloque la livraison | **Renforcé** — run_id, appels, durées, erreurs, correction et gate COO ajoutés ; agents encore limités aux appels IA et intégrations HTTP du backend |
| 3. Atelier de production | Générer les fichiers web en cohérence, valider HTML/CSS/JS et préserver les fichiers existants | Trois fichiers cohérents, liens locaux vérifiés, aucun fichier incomplet accepté | **Renforcé** — validation structurelle obligatoire avant génération finale et écriture GitHub |
| 4. QA professionnel | Tests structurels, sécurité, responsive, accessibilité et navigateur | Rapport PASS/FAIL/NON TESTÉ et blocage P0/P1 | **Partiel** — tests structurels automatisés actifs ; navigateur, responsive réel et accessibilité automatisée restent NON TESTÉS |
| 5. Intégrations | GitHub branches/PR, Supabase, Groq, quotas, reprise et historique | Erreurs fournisseurs gérées, aucune donnée/secrets exposés, traçabilité | **Renforcé** — diagnostics réels, persistance serveur optionnelle via clé de service Supabase, approbations sensibles et fusion GitHub contrôlée |
| 6. Livraison contrôlée | Prévisualisation, revue humaine, PR brouillon et déploiement maîtrisé | Preuve du commit, tests, URL et état du déploiement | **Partiel** — branche isolée et PR brouillon existantes ; validation de bout en bout à compléter |
| 7. Amélioration continue | Tableau de bord, mesure des performances des rôles, suivi et rapports | Indicateurs basés sur exécutions réelles, alertes sans faux positifs | **À construire** |

## Priorités d'exécution

### P0 — Orchestration fiable
- Définir un format commun de mission, tâche, livrable, preuve et statut.
- Faire produire au COO un plan de tâches avant les appels spécialistes.
- Enregistrer les résultats de chaque rôle et les dépendances.
- Exécuter les revues croisées et le QA après production.
- Autoriser le correcteur à traiter uniquement les défauts identifiés.
- Bloquer toute livraison si un contrôle P0/P1 échoue ou reste NON TESTÉ.
- Limiter les appels au moteur, les tailles de contexte et les tentatives pour éviter les dépassements Groq.

### P1 — Validation des livrables web
- Vérifier les trois fichiers requis, leurs tailles et leur complétude.
- Contrôler que HTML référence réellement `style.css` et `app.js`.
- Vérifier les identifiants/classes utilisés par le JavaScript et présents dans le HTML.
- Détecter les liens internes cassés, formulaires sans comportement et scripts/styles inline non autorisés.
- Ajouter les validations syntaxiques disponibles dans la CI ; marquer explicitement les tests navigateur non exécutés.

### P1 — Traçabilité et sécurité
- Associer chaque exécution à un identifiant de mission et un horodatage.
- Conserver le statut, le rôle, le modèle, la durée, les erreurs et le résumé des résultats sans stocker de secrets.
- Ne jamais écrire automatiquement sur la branche principale.
- Garder la fusion, publication, suppression, dépense et modification des données protégées sous contrôle humain.
- Ne pas stocker de clés API dans le frontend ou dans les rapports.

### P2 — Tableau de bord et performance
- Afficher le statut réel des missions et des contrôles.
- Mesurer taux de réussite, temps, appels, erreurs de quota et corrections par rôle.
- Séparer les mesures réelles des évaluations indicatives du moteur IA.
- Ajouter les rapports périodiques uniquement à partir de données observées.

## Règles d'acceptation

- **P0 bloquant** : fuite de secret, accès non autorisé, perte de données, service indisponible ou parcours principal cassé. Livraison interdite.
- **P1 majeur** : fonction essentielle dégradée, incohérence entre fichiers ou contrôle important échoué. Correction obligatoire avant livraison.
- **P2 mineur** : défaut non critique, documenté et planifié.
- Un test non exécuté reste **NON TESTÉ**, jamais PASS.
- Une réponse du modèle ou une note automatique ne constitue pas une preuve d'exécution.
- Toute modification du code doit déclencher les tests de non-régression.
- Les secrets, données Supabase, permissions et actions irréversibles restent protégés.

## Journal de mise en œuvre

| Date | Changement | Preuve |
|---|---|---|
| 2026-12-16 | Ajout du plan de développement dans le dépôt | Commit `b1014b37de161ae5a258f8fd8950dcd42f9299e8` |
| 2026-12-16 | Première orchestration séquentielle COO/spécialistes/QA/correcteur et interface de lancement | Commits `a93d2b550682344d76e728bce5b16287bfcddb2e`, `1476a77d9e8c443aa91dcc0b6df4d000d3fa3f7b`, `6fe860a968abb1e3e6fbca9ddbddddde5528bd6d`, correction `c9b9825b997f9755d15de1cf731d7c1eb18d8302` et tests `ac949cd103deaf498e86b22e37c1e53a559fb07b` ; CI backend et 15 contrôles live verts sur `ac949cd` ; déploiement Render non encore confirmé |

| 2026-12-16 | Renforcement de l'orchestration : remplacements complets exigés du correcteur, QA indépendant conservé, rôles spécialistes sans doublons, contrôle JavaScript dans la CI et 16e test live d'authentification | CI backend verte : 18 tests sur `544c4c6`; 16e test live échoue encore avec HTTP 404, preuve que l'API Render n'a pas encore reçu la nouvelle route. Dernier déploiement Render consulté : `576b3afa31fb73bd06d86ffffc1d1d92a38ccb6a`. |
