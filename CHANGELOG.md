# Changelog

## 2027-01-01
- Relecture de session : bouton « 📖 Relire une session » sur l'accueil (pistes ayant au moins une leçon terminée). Liste des sessions (titre, date, résultat), puis affichage de la leçon en lecture seule — sans quiz ni exercice de rappel, aucune écriture dans la progression, aucun appel IA (leçon servie depuis le cache). Nouvelle route `/api/sessions` (web_app.py). sw v3.

## 2027-01-01
- Schémas Mermaid pédagogiques : une leçon dont le sujet s'y prête (processus, flux, hiérarchie, cycle, relations entre composants) inclut un petit diagramme schema_mermaid (2-6 nœuds, flowchart TD/LR) ; sinon chaîne vide — un schéma gratuit est du bruit, pas de l'apprentissage. Rendu dans la SPA par un mini-moteur SVG sans dépendance externe (sous-ensemble Mermaid) : schéma vide, non parsable, cyclique ou trop gros = pas affiché, aucune erreur visible. Les leçons déjà en cache ne sont pas régénérées. sw v2.

## 2026-12-26
- Rappel actif à format varié : la question ouverte écrite de fin de leçon est remplacée par un exercice tiré au hasard (QCM, cas pratique court ou fiche à cocher) — le mentor produit le contenu, l'apprenant coche / choisit / répond court (`/api/recall`, `/api/recall_answer`, exercice mis en cache par leçon).
- Fiches enregistrées : chaque leçon terminée produit une fiche (points validés + explication), stockée dans `fiches.json` et consultable via « 💾 Mes fiches » (`/api/fiches`).

## 2026-12-15 (3)
- Fix upload PDF depuis Google Drive (Android) : lecture locale du fichier avant envoi (un fichier Drive « virtuel » non téléchargé est détecté immédiatement avec un message explicite), envoi en octets bruts + nom en en-tête base64 (plus fiable que multipart), garde-fou > 25 Mo côté client et 60 Mo côté serveur (413 rapide).

## 2026-12-15 (2)
- Contrôle des notes (bloquant) : audit avant le plan — erreurs factuelles, incohérences, obsolescence, points à vérifier, langue détectée ; l'apprenant corrige ou valide (PR #10).
- Import PDF : « 📄 Importer un PDF » extrait le texte côté serveur (`pypdf`, ajouté aux requirements) ; PDF scanné détecté et signalé (OCR non inclus).
- Traduction : des notes en langue étrangère peuvent être traduites en français avant l'audit (`/api/translate`).

## 2026-12-15
- Suppression des pistes de test « claude » et « linux » (PR #7) : l'accueil ne liste plus que les formations créées à la demande.
- Nouveau : « Apprendre depuis mes notes » (PR #8) — coller un cours ou des notes, le plan et les leçons s'appuient uniquement sur ce contenu (règles anti-invention dans les prompts, notes stockées dans `formations.json`).
- Badge de version : la version de l'appli (commit + date Git) s'affiche en tête du pied de page (PR #9).

## 2026-12-01
- PWA installable : manifest, icônes, service worker (`mentor-ia-v1`).
- Bug « Évaluer ma réponse » : `evaluate()` entrait en conflit avec `document.evaluate()` natif — renommée `evaluateAnswer()` (`d8d2564`).
- Route `/api/version` + pied de version (Python, libs, modèle) (`4211267`), feedback réponse vide et durée d'évaluation indiquée (`5ca5d90`).

## 2026-11-21
- Déploiement validé de bout en bout dans le LXC 103 (services systemd mentor-web / mentor-rappels / mentor-bot).
- Correctifs d'installation : python-telegram-bot >= 21 (`e16ee09`), mistralai < 2 (`dc7b053`), max_tokens relevés — le modèle raisonne par défaut (`3cb8408`).

## 2026-11-13
- Flux « formation à la demande » : carte « Apprendre ce qui t'intéresse », `/api/plan`, création/suppression de formations `perso-*` (PR #5).

## 2026-11-12
- Migration API Anthropic → Mistral AI, `mistral-large-latest` (PR #4).

## 2026-10-01
- File « à revoir » + mode révision dans la SPA (PR #2) ; verrou global sur les stores JSON, écriture atomique, `MENTOR_API_KEY` protégeant `/api/*` (PR #3).

## 2026-09-30
- Règles d'honnêteté / anti-hallucination dans les system prompts (PR #1) ; retrait du chat_id Telegram fui.
