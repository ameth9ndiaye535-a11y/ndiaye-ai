# NDIAYE AI

Interface de départ du centre de commande NDIAYE AI.

## État actuel

Cette première version est un **prototype frontend** : tableau de bord, navigation, agents spécialisés, création de missions de démonstration et centre d'approbation simulé dans le navigateur.

Elle n'est pas encore connectée à un modèle IA, à une base de données ni à des outils externes. Les missions et validations de cette version sont temporaires et disparaissent au rechargement.

## Publication

Le projet peut être publié gratuitement avec GitHub Pages :
1. Ouvrir **Settings → Pages** dans le dépôt.
2. Dans **Build and deployment**, choisir **Deploy from a branch**.
3. Sélectionner la branche `main` et le dossier `/ (root)), puis enregistrer.

## Prochaine étape technique

Pour obtenir un véritable agent supervisé, il faudra ajouter un backend sécurisé, connecter un fournisseur de modèle IA, enregistrer les missions dans une base de données et définir des outils avec permissions. Les clés API doivent rester côté serveur dans des variables d'environnement, jamais dans le code frontend public.

Les actions sensibles (publication, suppression, dépense, envoi externe) devront rester bloquées jusqu'à une approbation explicite de l'administrateur.
