#!/usr/bin/env python3
# ============================================
# Web app "Mentor IA" — Flask
# Sert une page responsive (tél/tablette), génère les leçons via le mentor
# Claude, évalue les réponses libres, et sauvegarde la progression.
# ============================================

import base64
import json
import logging
import os
import random
import threading
from datetime import datetime

from flask import Flask, Response, jsonify, request

import curriculum
import mentor

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

app = Flask(__name__, static_folder="static", static_url_path="")

# Taille max d'upload (PDF) : échec rapide en 413 plutôt qu'un transfert qui traîne.
app.config["MAX_CONTENT_LENGTH"] = 60 * 1024 * 1024

PROGRESS_FILE = "web_progress.json"
CACHE_FILE = "lessons_cache.json"
FICHES_FILE = "fiches.json"  # trace pédagogique de chaque leçon terminée

# Clé d'accès API (optionnelle) : si MENTOR_API_KEY est définie dans .env,
# toutes les routes /api/* exigent l'en-tête X-Mentor-Key (ou ?key=).
# La page est servie avec la clé injectée, donc la SPA fonctionne sans action
# de l'utilisateur ; mais un client externe sans clé est rejeté (401).
MENTOR_API_KEY = os.environ.get("MENTOR_API_KEY", "").strip()

# Verrou global : Flask est multi-threadé, les fichiers JSON ne supportent pas
# les accès concurrents (lecture-modification-écriture).
_JSON_LOCK = threading.RLock()


# --------------------------------------------------
# Petits stores JSON
# --------------------------------------------------
def _load(path, default):
    if not os.path.exists(path):
        return default
    with _JSON_LOCK:
        with open(path, "r") as f:
            return json.load(f)


def _save(path, data):
    # Écriture atomique : jamais de fichier à moitié écrit en cas de crash.
    tmp = f"{path}.tmp"
    with _JSON_LOCK:
        with open(tmp, "w") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        os.replace(tmp, path)


def _cert_progress(cert_id):
    db = _load(PROGRESS_FILE, {})
    return db.get(cert_id, {"index": 0, "completed": [], "a_revoir": [], "last_ts": ""})


def _set_cert_progress(cert_id, data):
    db = _load(PROGRESS_FILE, {})
    db[cert_id] = data
    _save(PROGRESS_FILE, db)


# --------------------------------------------------
# Leçons : génération + cache (stable pour la révision espacée)
# --------------------------------------------------
def _lesson_cached(cert_id, index):
    cache = _load(CACHE_FILE, {})
    return cache.get(f"{cert_id}:{index}")


def _cache_lesson(cert_id, index, lecon):
    cache = _load(CACHE_FILE, {})
    cache[f"{cert_id}:{index}"] = lecon
    _save(CACHE_FILE, cache)


# --------------------------------------------------
# Routes
# --------------------------------------------------
@app.before_request
def _check_key():
    if not MENTOR_API_KEY or not request.path.startswith("/api/"):
        return None
    key = request.headers.get("X-Mentor-Key", "") or request.args.get("key", "")
    if key != MENTOR_API_KEY:
        return jsonify({"error": "Clé d'accès invalide ou absente"}), 401
    return None


@app.route("/")
def index():
    # La clé (si définie) est injectée dans la page pour que la SPA puisse
    # appeler l'API ; elle n'est jamais committée dans le repo.
    with open(os.path.join("static", "index.html"), "r", encoding="utf-8") as f:
        html = f.read()
    return html.replace("__MENTOR_KEY__", MENTOR_API_KEY)


# --------------------------------------------------
# Icônes PWA : les PNG sont stockés en base64 dans static/*.png.b64
# (le repo ne contient pas de binaire), servis ici en image/png.
# --------------------------------------------------
def _icon_png(nom):
    with open(os.path.join("static", f"{nom}.png.b64"), "r") as f:
        return Response(base64.b64decode(f.read()), mimetype="image/png")


@app.route("/icon-192.png")
def icon_192():
    return _icon_png("icon-192")


@app.route("/icon-512.png")
def icon_512():
    return _icon_png("icon-512")


@app.route("/apple-touch-icon.png")
def apple_touch_icon():
    return _icon_png("apple-touch-icon")


@app.route("/api/version")
def version():
    """Numéros de version (appli, Python, libs, modèle) affichés dans l'appli."""
    import platform
    import subprocess
    from importlib import metadata

    def _v(paquet):
        try:
            return metadata.version(paquet)
        except Exception:
            return "?"

    def _git():
        # Version de l'appli = commit + date du dépôt (si git est disponible).
        try:
            sha = subprocess.run(
                ["git", "rev-parse", "--short", "HEAD"],
                capture_output=True, text=True, timeout=5,
            ).stdout.strip()
            date = subprocess.run(
                ["git", "log", "-1", "--format=%cs"],
                capture_output=True, text=True, timeout=5,
            ).stdout.strip()
            if sha:
                return f"{sha} ({date})" if date else sha
        except Exception:
            pass
        return ""

    return jsonify(
        {
            "app": _git(),
            "python": platform.python_version(),
            "flask": _v("flask"),
            "mistralai": _v("mistralai"),
            "python_telegram_bot": _v("python-telegram-bot"),
            "modele": mentor.MODEL,
        }
    )


@app.route("/api/certs")
def certs():
    data = []
    for cid, titre, desc, total, perso in curriculum.list_certs():
        prog = _cert_progress(cid)
        data.append(
            {
                "id": cid,
                "titre": titre,
                "description": desc,
                "total": total,
                "index": prog["index"],
                "done": len({c["index"] for c in prog["completed"]}),
                "arevoir": len(prog.get("a_revoir", [])),
                "perso": perso,
            }
        )
    return jsonify(data)


@app.route("/api/plan", methods=["POST"])
def plan():
    """Formation à la demande : une demande libre devient un plan proposé
    (rien n'est sauvegardé tant que l'apprenant ne valide pas)."""
    body = request.get_json(force=True)
    demande = (body.get("demande") or "").strip()
    notes = (body.get("notes") or "").strip()
    if len(demande) < 3 and len(notes) < 40:
        return jsonify(
            {
                "error": (
                    "Décris ce que tu veux apprendre en quelques mots, "
                    "ou colle au moins quelques lignes de notes."
                )
            }
        ), 400
    try:
        proposition = mentor.proposer_plan(demande, notes=notes or None)
    except Exception as e:
        logger.exception("Échec proposition de plan")
        return jsonify({"error": f"Plan impossible : {e}"}), 502
    return jsonify({"plan": proposition})


@app.route("/api/formations", methods=["POST"])
def formations_create():
    """Valide un plan proposé : la formation est créée et listée à l'accueil."""
    body = request.get_json(force=True)
    p = body.get("plan") or {}
    notes = (body.get("notes") or "").strip()
    modules = p.get("modules") or []
    if not p.get("titre") or not modules:
        return jsonify({"error": "Plan invalide."}), 400
    cert = {
        "titre": str(p["titre"]),
        "description": str(p.get("description", "")),
        "modules": [
            {"titre": str(m.get("titre", "")), "sujets": [str(s) for s in (m.get("sujets") or [])]}
            for m in modules
            if m.get("sujets")
        ],
    }
    if not cert["modules"]:
        return jsonify({"error": "Plan invalide."}), 400
    if notes:
        # Formation « depuis mes notes » : le contenu de référence est stocké
        # avec la piste et réinjecté à chaque génération de leçon.
        cert["notes"] = notes
    cert_id = "perso-" + datetime.now().strftime("%Y%m%d%H%M%S")
    curriculum.add_formation(cert_id, cert)
    logger.info("Formation sur mesure créée : %s (%s)", cert_id, cert["titre"])
    return jsonify({"id": cert_id})


@app.route("/api/formations/<cert_id>", methods=["DELETE"])
def formations_delete(cert_id):
    """Supprime une formation sur mesure + sa progression et ses leçons cachées."""
    if not cert_id.startswith("perso-"):
        return jsonify({"error": "Seules les formations sur mesure peuvent être supprimées."}), 403
    deleted = curriculum.delete_formation(cert_id)
    if deleted:
        prog = _load(PROGRESS_FILE, {})
        prog.pop(cert_id, None)
        _save(PROGRESS_FILE, prog)
        cache = _load(CACHE_FILE, {})
        for k in [k for k in cache if k.startswith(f"{cert_id}:")]:
            del cache[k]
        _save(CACHE_FILE, cache)
    return jsonify({"deleted": deleted})


@app.route("/api/audit", methods=["POST"])
def audit_notes():
    """Contrôle des notes AVANT la formation : erreurs, incohérences,
    obsolescence, langue. Bloquant côté UI : l'apprenant valide ou corrige."""
    body = request.get_json(force=True)
    notes = (body.get("notes") or "").strip()
    if len(notes) < 40:
        return jsonify({"error": "Colle au moins quelques lignes de notes à relire."}), 400
    try:
        result = mentor.auditer_notes(notes)
    except Exception as e:
        logger.exception("Échec audit des notes")
        return jsonify({"error": f"Audit impossible : {e}"}), 502
    return jsonify(result)


@app.route("/api/translate", methods=["POST"])
def translate_notes():
    """Traduit les notes en français (ex. cours PDF importé en anglais)."""
    body = request.get_json(force=True)
    notes = (body.get("notes") or "").strip()
    if len(notes) < 40:
        return jsonify({"error": "Notes trop courtes pour une traduction."}), 400
    try:
        texte = mentor.traduire_notes(notes)
    except Exception as e:
        logger.exception("Échec traduction des notes")
        return jsonify({"error": f"Traduction impossible : {e}"}), 502
    if not texte.strip():
        return jsonify({"error": "Traduction vide, réessaie."}), 502
    return jsonify({"texte": texte})


@app.route("/api/extract", methods=["POST"])
def extract_pdf():
    """Extraction de texte d'un PDF (upload) pour remplir la zone « mes notes ».

    Deux formats acceptés :
    - multipart classique (champ « fichier ») ;
    - corps brut = octets du PDF (envoyé par la PWA, plus fiable sur mobile),
      nom du fichier dans l'en-tête X-Fichier-Nom encodé en base64 UTF-8.
    """
    import base64
    import io

    f = request.files.get("fichier")
    if f is not None:
        filename = f.filename or ""
        stream = f.stream
    else:
        nom_b64 = request.headers.get("X-Fichier-Nom", "")
        try:
            filename = base64.b64decode(nom_b64).decode("utf-8", "replace") if nom_b64 else ""
        except Exception:
            filename = ""
        stream = io.BytesIO(request.get_data(cache=False))

    if not filename:
        return jsonify({"error": "Aucun fichier reçu."}), 400
    if not filename.lower().endswith(".pdf"):
        return jsonify({"error": "Seuls les fichiers PDF sont acceptés."}), 400
    try:
        import pypdf
    except ImportError:
        return jsonify(
            {
                "error": (
                    "Extraction PDF indisponible : pypdf n'est pas installé "
                    "sur le serveur (pip install pypdf)."
                )
            }
        ), 501
    try:
        reader = pypdf.PdfReader(stream)
        pages = [page.extract_text() or "" for page in reader.pages]
        texte = "\n\n".join(p.strip() for p in pages if p.strip())
    except Exception as e:
        logger.exception("Échec extraction PDF")
        return jsonify({"error": f"Extraction impossible : {e}"}), 502
    if len(texte) < 40:
        return jsonify(
            {
                "error": (
                    "Aucun texte extrait : ce PDF est probablement scanné "
                    "(images), l'extraction nécessite un OCR."
                )
            }
        ), 422
    # Garde-fou : tronque les documents très longs (contexte du modèle).
    limite = 100_000
    tronque = len(texte) > limite
    if tronque:
        texte = texte[:limite]
    return jsonify({"texte": texte, "pages": len(reader.pages), "tronque": tronque})


@app.route("/api/lesson")
def lesson():
    cert_id = request.args.get("cert", "")
    index = int(request.args.get("index", 0))

    info = curriculum.get_sujet(cert_id, index)
    if info is None:
        return jsonify({"done": True, "message": "Piste terminée 🎉"})

    cert, module, sujet, pos, total = info

    lecon = _lesson_cached(cert_id, index)
    if lecon is None:
        try:
            lecon = mentor.generer_lecon(
                cert["titre"], module["titre"], sujet, pos, total,
                notes=cert.get("notes"),
            )
            _cache_lesson(cert_id, index, lecon)
        except Exception as e:
            logger.exception("Échec génération leçon")
            return jsonify({"error": f"Génération impossible : {e}"}), 502

    return jsonify(
        {
            "done": False,
            "cert": cert_id,
            "cert_titre": cert["titre"],
            "module": module["titre"],
            "sujet": sujet,
            "position": pos,
            "total": total,
            "lecon": lecon,
        }
    )


@app.route("/api/answer", methods=["POST"])
def answer():
    """QCM : vérifie la lettre, enregistre la progression, avance l'index."""
    body = request.get_json(force=True)
    cert_id = body.get("cert", "")
    index = int(body.get("index", 0))
    reponse = (body.get("reponse") or "").strip().upper()

    lecon = _lesson_cached(cert_id, index)
    if not lecon:
        return jsonify({"error": "Leçon introuvable"}), 404

    bonne = lecon["quiz"]["reponse"]
    correct = reponse == bonne

    prog = _cert_progress(cert_id)
    prog["completed"] = [c for c in prog["completed"] if c["index"] != index]
    prog["completed"].append(
        {"index": index, "ts": datetime.now().isoformat(), "correct": correct}
    )
    prog["index"] = max(prog["index"], index + 1)
    prog["last_ts"] = datetime.now().isoformat()

    a_revoir = prog.setdefault("a_revoir", [])
    if correct:
        if index in a_revoir:
            a_revoir.remove(index)
    elif index not in a_revoir:
        a_revoir.append(index)
    prog["a_revoir"] = a_revoir
    _set_cert_progress(cert_id, prog)

    return jsonify(
        {
            "correct": correct,
            "bonne": bonne,
            "explication": lecon["quiz"]["explication"],
            "arevoir": len(a_revoir),
        }
    )


@app.route("/api/evaluate", methods=["POST"])
def evaluate():
    """Question ouverte : le mentor évalue la réponse libre."""
    body = request.get_json(force=True)
    cert_id = body.get("cert", "")
    index = int(body.get("index", 0))
    reponse = (body.get("reponse") or "").strip()

    if not reponse:
        return jsonify({"error": "Réponse vide"}), 400

    lecon = _lesson_cached(cert_id, index)
    if not lecon:
        return jsonify({"error": "Leçon introuvable"}), 404

    info = curriculum.get_sujet(cert_id, index)
    sujet = info[2] if info else lecon["titre"]
    attendu = " ; ".join(lecon["points_cles"])

    try:
        result = mentor.evaluer_reponse(
            sujet, lecon["question_ouverte"], attendu, reponse
        )
    except Exception as e:
        logger.exception("Échec évaluation")
        return jsonify({"error": f"Évaluation impossible : {e}"}), 502

    prog = _cert_progress(cert_id)
    a_revoir = prog.setdefault("a_revoir", [])
    if result.get("correct"):
        if index in a_revoir:
            a_revoir.remove(index)
    elif index not in a_revoir:
        a_revoir.append(index)
    prog["a_revoir"] = a_revoir
    _set_cert_progress(cert_id, prog)
    result["arevoir"] = len(a_revoir)

    return jsonify(result)


# --------------------------------------------------
# Exercice de rappel actif : format varié + fiches enregistrées
# --------------------------------------------------
@app.route("/api/recall")
def recall():
    """Exercice de rappel actif de fin de leçon : format tiré au hasard
    (QCM, cas pratique ou fiche à valider), stable par leçon (cache).
    Le mentor produit le contenu, l'apprenant coche / choisit / répond court.
    La correction ne quitte jamais le serveur."""
    cert_id = request.args.get("cert", "")
    index = int(request.args.get("index", 0))
    lecon = _lesson_cached(cert_id, index)
    if not lecon:
        return jsonify({"error": "Leçon introuvable"}), 404

    cache = _load(CACHE_FILE, {})
    key = f"{cert_id}:{index}:recall"
    exo = cache.get(key)
    if exo is None:
        fmt = random.choice(("qcm", "cas", "fiche"))
        info = curriculum.get_sujet(cert_id, index)
        sujet = info[2] if info else lecon["titre"]
        try:
            exo = mentor.generer_exercice_recall(sujet, lecon["titre"], lecon["points_cles"], fmt)
        except Exception as e:
            logger.exception("Échec génération de l'exercice de rappel")
            return jsonify({"error": f"Exercice impossible : {e}"}), 502
        cache[key] = exo
        _save(CACHE_FILE, cache)

    safe = {
        "format": exo.get("format", "fiche"),
        "enonce": exo.get("enonce", ""),
        "choix": exo.get("choix", []),
    }
    if safe["format"] == "fiche":
        safe["points"] = [p["texte"] for p in exo.get("points", [])]
    return jsonify(safe)


@app.route("/api/recall_answer", methods=["POST"])
def recall_answer():
    """Corrige la réponse à l'exercice de rappel, met à jour la file
    « à revoir » et enregistre la fiche de la leçon (trace pédagogique),
    quel que soit le format et le résultat."""
    body = request.get_json(force=True)
    cert_id = body.get("cert", "")
    index = int(body.get("index", 0))
    reponse = body.get("reponse")

    lecon = _lesson_cached(cert_id, index)
    cache = _load(CACHE_FILE, {})
    exo = cache.get(f"{cert_id}:{index}:recall")
    if not exo or not lecon:
        return jsonify({"error": "Exercice introuvable"}), 404

    fmt = exo.get("format", "fiche")
    correct = False
    feedback = ""
    conseil = ""
    score = None
    fiche_points = []

    if fmt == "qcm":
        bonne = exo.get("reponse", "A")
        correct = (reponse or "").strip().upper() == bonne
        feedback = exo.get("explication", "")
        choix = exo.get("choix", [])
        i = "ABCD".find(bonne)
        bonne_txt = choix[i].strip() if 0 <= i < len(choix) else ""
        fiche_points = [f"{exo.get('enonce', '')} — {bonne_txt}", feedback] + lecon.get("points_cles", [])
    elif fmt == "cas":
        reponse_txt = (reponse or "").strip()
        if not reponse_txt:
            return jsonify({"error": "Réponse vide"}), 400
        info = curriculum.get_sujet(cert_id, index)
        sujet = info[2] if info else lecon["titre"]
        try:
            result = mentor.evaluer_reponse(sujet, exo.get("enonce", ""), exo.get("attendu", ""), reponse_txt)
        except Exception as e:
            logger.exception("Échec évaluation du cas pratique")
            return jsonify({"error": f"Évaluation impossible : {e}"}), 502
        correct = bool(result.get("correct"))
        score = result.get("score")
        feedback = result.get("feedback", "")
        conseil = result.get("conseil", "")
        fiche_points = [exo.get("enonce", ""), f"Résolution : {exo.get('explication', '')}"] + lecon.get("points_cles", [])
    else:  # fiche
        attendus = [bool(p.get("correct")) for p in exo.get("points", [])]
        recus = [bool(v) for v in (reponse or [])]
        if len(recus) != len(attendus):
            recus = (recus + [False] * len(attendus))[: len(attendus)]
        correct = recus == attendus
        fiche_points = [p["texte"] for p, ok in zip(exo.get("points", []), attendus) if ok] + lecon.get("points_cles", [])
        feedback = "" if correct else "Certaines cases étaient à cocher ou à décocher — regarde la correction."

    prog = _cert_progress(cert_id)
    a_revoir = prog.setdefault("a_revoir", [])
    if correct:
        if index in a_revoir:
            a_revoir.remove(index)
    elif index not in a_revoir:
        a_revoir.append(index)
    prog["a_revoir"] = a_revoir
    prog["last_ts"] = datetime.now().isoformat()
    _set_cert_progress(cert_id, prog)

    fiches = _load(FICHES_FILE, {})
    fiches.setdefault(cert_id, {})[str(index)] = {
        "titre": lecon.get("titre", ""),
        "format": fmt,
        "points": fiche_points,
        "correct": correct,
        "ts": datetime.now().isoformat(),
    }
    _save(FICHES_FILE, fiches)

    resp = {
        "format": fmt,
        "correct": correct,
        "feedback": feedback,
        "arevoir": len(a_revoir),
    }
    if conseil:
        resp["conseil"] = conseil
    if score is not None:
        resp["score"] = score
    if fmt == "qcm":
        resp["bonne"] = exo.get("reponse", "A")
    if fmt == "fiche":
        resp["correction"] = [
            {"texte": p["texte"], "correct": bool(p.get("correct"))} for p in exo.get("points", [])
        ]
    return jsonify(resp)


@app.route("/api/fiches")
def fiches():
    """Fiches enregistrées des leçons terminées (trace pédagogique)."""
    cert_id = request.args.get("cert", "")
    data = _load(FICHES_FILE, {}).get(cert_id, {})
    indexes = sorted(data, key=lambda k: int(k))
    return jsonify({"cert": cert_id, "fiches": [data[k] for k in indexes]})


@app.route("/api/review")
def review():
    """Leçons ratées (file « à revoir »), dans l'ordre des échecs."""
    cert_id = request.args.get("cert", "")
    prog = _cert_progress(cert_id)
    return jsonify({"cert": cert_id, "indexes": prog.get("a_revoir", [])})


@app.route("/api/sessions")
def sessions():
    """Sessions terminées d'une piste, pour relire une leçon (lecture seule :
    aucun effet sur la progression). Les titres viennent du cache de leçons."""
    cert_id = request.args.get("cert", "")
    prog = _cert_progress(cert_id)
    cache = _load(CACHE_FILE, {})
    out = []
    for c in prog.get("completed", []):
        lecon = cache.get(f"{cert_id}:{c['index']}")
        out.append(
            {
                "index": c["index"],
                "ts": c.get("ts", ""),
                "correct": bool(c.get("correct")),
                "titre": (lecon or {}).get("titre", ""),
            }
        )
    out.sort(key=lambda s: s["index"])
    return jsonify({"cert": cert_id, "sessions": out})


@app.route("/api/progress")
def progress():
    cert_id = request.args.get("cert", "")
    prog = _cert_progress(cert_id)
    total = curriculum.total_lecons(cert_id)
    done = {c["index"] for c in prog["completed"]}
    bons = sum(1 for c in prog["completed"] if c["correct"])
    return jsonify(
        {
            "total": total,
            "done": len(done),
            "correct": bons,
            "index": prog["index"],
            "last_ts": prog["last_ts"],
        }
    )


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    logger.info("🌐 Mentor IA sur http://0.0.0.0:%d", port)
    app.run(host="0.0.0.0", port=port, debug=False)
