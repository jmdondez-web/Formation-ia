# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Projet

Bot Telegram de formation IA en français, pensé pour un apprentissage adapté TDAH
(leçons courtes, quiz, répétition espacée). L'utilisateur progresse par
**formations** : toutes sont créées à la demande via la web app (les pistes de
test historiques `claude` et `linux` ont été retirées le 15/12/2026).
Le bot _entraîne_ à l'examen, il ne délivre pas de diplôme officiel. Tout le texte
utilisateur est en français.

## Commandes

```bash
source venv/bin/activate            # toujours activer le venv d'abord

# --- Web app "Mentor IA" (chemin principal) ---
python web_app.py                   # sert la page responsive + API (défaut PORT=8000)
PORT=8001 python web_app.py         # changer de port si besoin
python reminders.py                 # rappels Telegram basés sur la progression web
python mentor.py                    # teste la génération d'une leçon (appel API)

# --- Bot Telegram historique (autre chemin) ---
python bot_telegram.py              # le bot par certifications (polling Telegram)
python scheduler.py                 # rappels de révision du bot

./setup.sh                          # install système + venv + saisie du token (Ubuntu)
pip install -r requirements.txt     # dépendances : mistralai, flask, python-telegram-bot
```

Il n'y a ni tests, ni linter, ni build configurés. Chaque service est un processus
longue durée indépendant.

> ⚠️ **Ports** : le **carnet alimentaire** de l'utilisateur (autre projet) tourne sur
> **8080**. La web app mentor utilise **8000** par défaut — ne pas réutiliser 8080.
> Vérifier les ports libres avec `ss -tlnp` avant de lancer.

### Déploiement (production locale, en place)

> **Migration en cours (01/10/2026)** : le mentor redéménage vers le **LXC 103**
> (Proxmox VE, IP fixe 192.168.1.103, port 8000). Le déploiement cible utilise des
> **services systemd root** (`deploy/mentor-web.service` + `mentor-rappels.service`)
> qui remplacent tmux ; la procédure complète est dans **`DEPLOY-LXC.md`**.
> `MENTOR_API_KEY` (optionnelle, `.env`) protège toutes les routes `/api/*`
> (en-tête `X-Mentor-Key` ou `?key=`) ; la page est servie avec la clé injectée.

Historique (ancienne VM, à remplacer par le LXC) :
Le mentor tourne **en permanence** via `start.sh` → session **tmux** `formation`
(2 fenêtres : `web`, `rappels`), chaque process ayant une boucle de **relance auto**.
Un **service systemd utilisateur** (`~/.config/systemd/user/formation.service`, copie
de référence dans `deploy/`) le démarre au boot — `Linger=yes` étant activé pour
`worff`, aucun sudo ni login n'est requis. Gérer avec
`systemctl --user {status,restart,stop} formation.service` (préfixer d'un
`export XDG_RUNTIME_DIR=/run/user/1000` dans un shell non-interactif).

**Accès mobile** : Tailscale Serve expose la VM en HTTPS sur
`https://ubuntu-srv.tail45201a.ts.net` (→ `127.0.0.1:8000`). Config serve persistante,
restaurée au boot par tailscaled. `sudo tailscale serve …` nécessite un vrai terminal
(le préfixe `!` de Claude Code n'a pas de TTY pour le mot de passe).

## Configuration

`.env` (format `CLE="valeur"`, **jamais** committé) contient :
- `TOKEN` — token du bot Telegram (@BotFather)
- `MISTRAL_API_KEY` — clé API Mistral (console.mistral.ai) pour `mentor.py` et `agent_claude.py`

Le `.env` est lu à la main, ligne par ligne (pas de `python-dotenv`) — voir
`load_env_var()`, dupliquée dans `agent_claude.py` et `scheduler.py`, et le parsing
inline dans `bot_telegram.py`.

## Architecture

### Web app "Mentor IA" (chemin principal, actuel)

Application Flask responsive (tél/tablette) où l'utilisateur suit des leçons et se
fait corriger « comme un vrai mentor », avec des rappels Telegram. Toutes les
formations sont créées à la demande et vivent dans `formations.json` ; les pistes
de test historiques `claude` et `linux` ont été retirées le 15/12/2026.

- `web_app.py` — serveur Flask. Sert `static/index.html` et expose l'API JSON :
  `/api/certs`, `/api/lesson`, `/api/answer` (QCM), `/api/evaluate` (réponse libre),
  `/api/progress`, `/api/review` (file des leçons ratées), `/api/recall` +
  `/api/recall_answer` (exercice de rappel à format varié), `/api/fiches`
  (fiches enregistrées), `/api/sessions` (sessions terminées d'une piste,
  relecture en lecture seule), `/api/audit`
  (contrôle des notes avant formation), `/api/translate` (traduction FR),
  `/api/extract` (extraction de texte PDF via `pypdf`).
- `mentor.py` — cœur IA. `generer_lecon()` et `evaluer_reponse()` appellent l'API
  Mistral (`mistral-large-latest`) avec un **system prompt fondé sur les neurosciences**
  (récupération active, chunking, double codage, élaboration, répétition espacée,
  format TDAH). LESSON_SCHEMA inclut un champ schema_mermaid : petit flowchart
  Mermaid SI ET SEULEMENT SI un diagramme apporte un vrai plus pédagogique, sinon
  chaîne vide (anti-bruit) ; rendu par un mini-moteur SVG dans la SPA (renderSchema()
  dans static/index.html), zéro dépendance externe. Sorties JSON **garanties** via `response_format` json_schema strict (sorties structurées Mistral).
  `evaluer_reponse` garde le même schéma strict EVAL_SCHEMA. `generer_exercice_recall()`
  produit l'exercice de rappel de fin de leçon en 3 formats (qcm / cas / fiche,
  `RECALL_SCHEMA` strict) : le mentor produit le contenu, l'apprenant coche ou répond court.
  `generer_lecon(..., notes=...)` et `proposer_plan(demande, notes=...)` gèrent le
  mode « depuis mes notes » : le contenu s'appuie UNIQUEMENT sur les notes fournies
  (règles anti-invention dans les prompts, `NOTES_PLAN_SYSTEM`).
  `auditer_notes()` relit les notes AVANT la formation (`AUDIT_SCHEMA` :
  langue, résumé, avis avec gravité erreur/incoherence/obsolete/doute/info —
  liste vide = notes saines, ne jamais inventer de problèmes). Le contrôle est
  **bloquant** côté UI : l'apprenant corrige ou valide explicitement.
  `traduire_notes()` traduit fidèlement en français (notes/PDF en anglais).
- `curriculum.py` — `CURRICULA` est **vide** (pistes de test retirées) ; toutes les
  pistes viennent de `formations.json`, même structure `cert_id → modules[] → sujets[]`.
  Les leçons sont **générées dynamiquement** par le mentor (pas de contenu en dur),
  puis **mises en cache** dans `lessons_cache.json` (stable pour la révision espacée).
  Indexation par index global à plat, comme le reste du projet.
- `static/index.html` — SPA mobile-first, JS vanilla, thème clair/sombre, rendu
  Markdown minimal maison. Flux : choix de piste → leçon + points clés → QCM corrigé
  → exercice de rappel actif à format varié (QCM, cas pratique, fiche à cocher : tiré au hasard côté serveur, mis en cache par leçon) → fiche enregistrée → suivante.
  « 📖 Relire une session » (accueil) réaffiche toute leçon terminée en lecture
  seule : contenu + points clés + schéma, sans quiz ni écriture (mode reread).
- `reminders.py` — rappels Telegram (J+1/J+3/J+7) lus depuis `web_progress.json`,
  envoyés à `TELEGRAM_CHAT_ID`, état dans `reminders_state.json`.

**Clé requise** : `MISTRAL_API_KEY` dans `.env` (sinon `/api/lesson` renvoie 502
avec un message clair — c'est le seul point qui bloque le fonctionnement complet).

**Persistance web** : `web_progress.json` = `{cert_id: {index, completed[], a_revoir[], last_ts}}`,
  écrit à chaque action. `a_revoir` liste les index ratés (QCM ou question ouverte),
  reproposés jusqu'à réussite via le mode révision de la SPA (bouton « Réviser » sur l'accueil).
  **fiches.json** — trace pédagogique écrite après chaque exercice de rappel : {cert_id: {index: {titre, format, points, correct, ts}}} (points validés + explication), consultable via « 💾 Mes fiches ».
  `formations.json` — pistes sur mesure créées via la carte « Apprendre ce qui t'intéresse »
  (`POST /api/plan` propose, `POST /api/formations` valide et crée, `DELETE /api/formations/<id>`
  supprime avec progression et cache). Les pistes perso sont marquées `perso` par
  `curriculum.list_certs()`. Une piste créée « depuis mes notes » porte un champ
  `notes` supplémentaire (contenu de référence de l'apprenant), réinjecté à chaque
  génération de leçon et purgé à la suppression.

### Bot Telegram historique (chemin parallèle)

Deux systèmes de contenu coexistent côté bot, et c'est le point le plus important à
comprendre :

1. **Contenu curé (actif)** — `certifications.py` : leçons, quiz et examens écrits en
   dur dans le dict `CERTIFICATIONS[cert_id]`. C'est **ce qu'utilise réellement le bot**.
   Structure : `cert → modules[] → lecons[] {titre, contenu, quiz}` plus un `examen
   {seuil, questions[]}`. API d'accès : `list_certifications`, `get_certification`,
   `total_lecons(cert_id)`, `get_lecon(cert_id, index)`, `get_examen(cert_id)`. Les
   leçons sont indexées par un **index global** à plat sur tous les modules.

2. **Contenu dynamique (non branché)** — `agent_claude.py` + `curriculum_tdah.py` :
   génère les leçons à la volée via l'API Mistral à partir du curriculum `CURRICULUM`
   (LLMs → Agents → Python avancé → RAG → Fine-tuning). `agent_claude.generer_lecon`
   demande à Mistral un JSON strict `{titre, contenu, quiz}` et le parse. **Ce chemin
   n'est pas appelé par `bot_telegram.py`** ; seul `scheduler.py` réutilise
   `curriculum_tdah.get_sujet` pour libeller ses rappels. Traiter ces deux modules
   comme un système parallèle/expérimental, pas comme la source du bot.

### Flux du bot (`bot_telegram.py`)

Handlers de commandes python-telegram-bot v20 (API async). Commandes :
`/start /certifications /commencer /lecon /quiz /examen /progression /reset`.
Une machine à états par utilisateur via le champ `mode` (`"lecon"` vs `"examen"`) :
`/quiz` route vers `_quiz_lecon` ou `_quiz_examen` selon le mode. L'examen n'est
débloqué qu'une fois **toutes** les leçons faites (`lecon >= total_lecons`) et réussi
si `ratio >= examen["seuil"]`.

### Persistance

`progression.json` — dict `{user_id: {cert, lecon, score, mode, exam_idx, exam_ok,
certifie, meilleur, date}}`, écrit à chaque action. `_default_user()` définit le schéma ;
`get_user()` fait une **migration douce** en remplissant les clés manquantes des vieux
enregistrements via `setdefault` — donc en ajoutant un champ utilisateur, l'ajouter là.
`scheduler.py` maintient en plus `revisions.json` (répétition espacée J+1/J+3/J+7,
vérifiée toutes les heures).

### Conventions

- Tout message utilisateur passe par `send_md()` : envoi Markdown avec **fallback texte
  brut** si Telegram rejette le Markdown (`BadRequest`). Le Markdown doit rester
  compatible Telegram (`*gras*`, blocs ` ``` `).
- Les ids de modèles Mistral sont cités par **id exact** (ex. `mistral-large-latest`,
  `mistral-medium-latest`, `mistral-small-latest`). Ne pas inventer de suffixes de date.
