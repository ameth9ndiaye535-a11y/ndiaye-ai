# Intégration n8n — NDIAYE AI

Cette intégration permet à un workflow n8n de transmettre une mission à l'orchestrateur NDIAYE AI existant.

## Fonctionnement
1. Reçoit une requête HTTP POST sur le webhook n8n.
2. Transmet body.mission à l'API NDIAYE AI sur Render.
3. NDIAYE AI exécute sa séquence COO → spécialistes → QA → correction/retest si nécessaire.
4. Renvoie le résultat JSON au demandeur.

Le workflow ne contourne pas le contrôle QA et ne publie rien sur GitHub. Le résultat reste soumis à validation humaine avant publication.

## Installation
1. Dans n8n, choisissez Import from File et importez workflow.json.
2. Dans Render, ouvrez le service ndiaye-ai-api puis Environment.
3. Ajoutez N8N_WEBHOOK_SECRET avec une valeur aléatoire longue (au moins 32 octets). Ne la publiez pas dans GitHub.
4. Dans le nœud Exécuter la mission NDIAYE AI, remplacez la valeur de démonstration du champ X-NDIAYE-N8N-TOKEN par la même valeur. Idéalement, utilisez une credential Header Auth n8n plutôt qu'un secret en clair dans le workflow.
5. Déployez la version Render qui contient ce changement, puis activez le workflow.
6. Appelez l'URL Production du webhook avec un JSON comme : {"mission":"Auditer mon site et proposer les corrections nécessaires"}.

## Sécurité
- Le secret n8n est distinct de la session Supabase administrateur.
- Il autorise uniquement l'accès à /api/agents/orchestrate.
- Il ne donne aucun accès direct à GitHub, Supabase, Render ou aux autres routes.
- Ne stockez jamais le secret dans un dépôt public. Si le secret est compromis, remplacez-le dans Render et n8n.
- Le workflow est importé inactif : vérifiez la configuration avant activation.

## Limites connues
Cette première passerelle n8n connecte le déclenchement et le retour des missions. Elle ne transforme pas encore chaque rôle IA en exécuteur d'outils indépendant. Les actions GitHub/Render/Supabase nécessitent des workflows et autorisations dédiés, avec approbation humaine pour les opérations sensibles.
