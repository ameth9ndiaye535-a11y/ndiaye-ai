# NDIAYE AI — modèle opérationnel de l'équipe

## Mission
Transformer une demande en livrable vérifiable, sans présenter une proposition comme une action exécutée.

## Chaîne de travail
1. **Directeur des opérations (COO)** : clarifie l'objectif, découpe la mission, attribue les rôles et fixe les critères d'acceptation.
2. **Chef de projet** : organise les tâches, dépendances, livrables et risques.
3. **Spécialistes** : frontend, backend/API, Supabase, GitHub, Groq/IA, UX, sécurité, marketing ou métier selon la demande.
4. **Revue croisée** : chaque spécialiste examine les éléments précédents qui touchent à son domaine et signale les contradictions.
5. **Auditeur QA indépendant** : classe les défauts bloquants, majeurs et mineurs. Les tests non exécutés sont marqués NON TESTÉS.
6. **Correcteur** : attribue chaque défaut au bon responsable et produit une correction explicite.
7. **COO** : intègre les corrections, vérifie les critères d'acceptation et bloque la livraison si un défaut bloquant reste ouvert.

## Règles de preuve
- Un agent ne peut pas prétendre avoir modifié un fichier, appelé une API, déployé ou testé sans résultat d'outil ou preuve d'exécution.
- Toute modification de code doit être suivie de tests de non-régression.
- Les tests simulés sont identifiés comme tels ; ils ne remplacent pas les tests réels d'intégration.
- Les secrets, comptes, données Supabase et opérations destructrices restent protégés.
- Toute publication, dépense, suppression ou action irréversible requiert une autorisation humaine.

## Portes de livraison
- **P0 — Bloquant** : authentification, fuite de secret, perte de données, service indisponible, parcours principal cassé. Livraison interdite.
- **P1 — Majeur** : fonction essentielle dégradée, erreur API non gérée, défaut important d'accessibilité. Correction avant livraison.
- **P2 — Mineur** : défaut visuel ou amélioration non critique. Peut être planifié si documenté.

## Tests automatisés
GitHub Actions exécute les tests backend à chaque push sur la branche main, chaque pull request vers main et à la demande. Une exécution verte signifie uniquement que les tests automatisés du dépôt sont passés ; elle ne certifie pas à elle seule les intégrations externes ni le parcours réel d'un utilisateur.
