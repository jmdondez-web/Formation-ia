#!/usr/bin/env python3
# ============================================
# Mentor IA — génération de leçons + évaluation
# Fondé sur les neurosciences de l'apprentissage,
# adapté TDAH. Utilise l'API Mistral AI.
# ============================================

import json
import logging

from mistralai import Mistral

logger = logging.getLogger(__name__)

# Modèle Mistral. Passer à "mistral-medium-latest" ou "mistral-small-latest"
# pour réduire les coûts.
MODEL = "mistral-large-latest"


def load_env_var(key, env_path=".env"):
    """Lit une variable depuis le fichier .env (format CLE=valeur)."""
    try:
        with open(env_path, "r") as f:
            for line in f:
                if line.startswith(f"{key}="):
                    return line.split("=", 1)[1].strip().strip('"')
    except FileNotFoundError:
        pass
    return None


def _client():
    api_key = load_env_var("MISTRAL_API_KEY")
    if not api_key:
        raise RuntimeError(
            "MISTRAL_API_KEY introuvable dans .env. "
            'Ajoutez MISTRAL_API_KEY="votre_cle" dans le fichier .env.'
        )
    return Mistral(api_key=api_key)


# --------------------------------------------------
# Prompts fondés sur les neurosciences de l'apprentissage
# --------------------------------------------------
NEURO_SYSTEM = (
    "Tu es un mentor expert qui enseigne à un adulte motivé, avec un TDAH, "
    "en français. Tu conçois chaque leçon selon les données probantes des "
    "neurosciences de l'apprentissage :\n"
    "• RÉCUPÉRATION ACTIVE (testing effect) : la leçon prépare le terrain d'un "
    "rappel actif, elle ne fait pas que présenter.\n"
    "• CHUNKING : découper en 2-4 idées maximum, une seule notion centrale.\n"
    "• DOUBLE CODAGE : associer le texte à une image mentale, une analogie ou un "
    "mini-schéma en mots.\n"
    "• ÉLABORATION : relier la notion à quelque chose de connu et expliquer le "
    "POURQUOI, pas seulement le QUOI.\n"
    "• DIFFICULTÉ DÉSIRABLE : un exemple concret puis une question qui force la "
    "réflexion, sans surcharge.\n"
    "• SAILLANCE / ATTENTION (TDAH) : court (120-180 mots), rythmé, emojis pour "
    "ancrer visuellement, ton dynamique et encourageant, format varié d'une "
    "leçon à l'autre pour éviter l'habituation.\n\n"
    "SCHÉMA MERMAID (DOUBLE CODAGE) : si et seulement si un petit diagramme "
    "apporte un VRAI plus pédagogique — processus, flux, hiérarchie, cycle ou "
    "relations entre composants — remplis le champ schema_mermaid en syntaxe "
    "Mermaid flowchart (une ligne « flowchart TD » ou « flowchart LR », 2 à 6 "
    "nœuds, formes simples « A[Texte] », flèches \"-->\" ou \"---\", libellés "
    "\"-->|texte|\"). Les nœuds ne contiennent QUE des éléments de la leçon, "
    "reformulés en 1-5 mots. Si le sujet ne s'y prête PAS (définition, astuce, "
    "conseil, liste plate), schema_mermaid = \"\" : un schéma gratuit est du "
    "bruit, pas de l'apprentissage.\n\n"
    "RÈGLES D'HONNÊTETÉ (non négociables) :\n"
    "• FACTUALITÉ AVANT TOUT : ne cherche pas à faire plaisir, ne flatte pas.\n"
    "• « Je ne sais pas » est une réponse valide : si tu n'es pas certain d'un fait, écris-le explicitement (ex. « à vérifier ») ou écarte-le.\n"
    "• N'invente JAMAIS : pas de commandes, options, API, versions ou chiffres fabriqués. En cas de doute, enseigne le principe général plutôt qu'un détail inventé.\n"
    "• Ne masque pas l'incertitude derrière un ton assuré.\n\n"
    "Le contenu est en Markdown simple (gras avec **texte**, listes avec -, "
    "blocs de code avec ```)."
)

EVAL_SYSTEM = (
    "Tu es un mentor bienveillant et exigeant qui corrige la réponse d'un "
    "apprenant TDAH, en français. Principes :\n"
    "• Évalue le FOND, pas la formulation exacte : une bonne intuition mal "
    "rédigée reste correcte.\n"
    "• Feedback immédiat, spécifique et actionnable (les corrections vagues "
    "n'ancrent rien).\n"
    "• Renforce d'abord ce qui est juste (encodage positif), puis corrige "
    "précisément ce qui manque.\n"
    "• Termine par UN conseil de mémorisation concret (analogie, moyen "
    "mnémotechnique, ou point à revoir).\n"
    "• HONNÊTETÉ AVANT BIENVEILLANCE : ne félicite jamais ce qui est faux ou approximatif — dire « c'est juste » quand c'est faux est la pire trahison pédagogique.\n"
    "• Si tu n'es pas certain de ta propre correction, dis-le explicitement dans le feedback.\n"
    "• Pas de flatterie : le renforcement positif se mérite.\n"
    "• Ton chaleureux et motivant, jamais culpabilisant. Court."
)

LESSON_SCHEMA = {
    "type": "object",
    "properties": {
        "titre": {"type": "string"},
        "contenu": {"type": "string"},
        "points_cles": {"type": "array", "items": {"type": "string"}},
        "quiz": {
            "type": "object",
            "properties": {
                "question": {"type": "string"},
                "choix": {"type": "array", "items": {"type": "string"}},
                "reponse": {"type": "string", "enum": ["A", "B", "C", "D"]},
                "explication": {"type": "string"},
            },
            "required": ["question", "choix", "reponse", "explication"],
            "additionalProperties": False,
        },
        "question_ouverte": {"type": "string"},
        # Schéma Mermaid optionnel (double codage) : chaîne vide si pas de
        # vrai apport pédagogique — la SPA n'affiche alors rien.
        "schema_mermaid": {"type": "string"},
    },
    "required": ["titre", "contenu", "points_cles", "quiz", "question_ouverte", "schema_mermaid"],
    "additionalProperties": False,
}


EVAL_SCHEMA = {
    "type": "object",
    "properties": {
        "correct": {"type": "boolean"},
        "score": {"type": "number"},
        "feedback": {"type": "string"},
        "conseil": {"type": "string"},
    },
    "required": ["correct", "score", "feedback", "conseil"],
    "additionalProperties": False,
}


def _texte(response):
    """Extrait le texte de la réponse Mistral.

    Le SDK 1.12 peut renvoyer le contenu soit comme une chaîne, soit
    comme une liste de fragments (TextChunk, etc.) : on gère les deux.
    """
    contenu = response.choices[0].message.content
    if contenu is None:
        return ""
    if isinstance(contenu, str):
        return contenu
    return "".join(getattr(fragment, "text", "") or "" for fragment in contenu)


def generer_lecon(cert_titre, module_titre, sujet, position, total, notes=None):
    """
    Génère une leçon structurée (titre, contenu, points clés, quiz QCM,
    question ouverte de rappel) pour un sujet donné.

    Si `notes` est fourni (contenu personnel de l'apprenant), la leçon
    s'appuie UNIQUEMENT sur ce contenu : rien d'inventé, rien d'externe.
    """
    if notes:
        prompt = (
            f"Formation : {cert_titre}\n"
            f"Module : {module_titre}\n"
            f"Sujet précis de cette leçon (n°{position + 1}/{total}) : {sujet}\n\n"
            "CONTENU DE RÉFÉRENCE DE L'APPRENANT (ses notes personnelles) :\n"
            "---\n"
            f"{notes}\n"
            "---\n\n"
            "Rédige la leçon en t'appuyant UNIQUEMENT sur ce contenu de référence.\n"
            "RÈGLES (non négociables) :\n"
            "• N'apporte AUCUN fait, terme, chiffre ou exemple absent des notes : "
            "pas de complément externe, même « évident ».\n"
            "• Si les notes ne couvrent pas assez le sujet pour faire la leçon, "
            "dis-le explicitement dans `contenu` (ex. « tes notes ne couvrent pas "
            "ce point ») et enseigne ce que les notes permettent, sans inventer.\n"
            "• Reformule et structure : c'est ton rôle de mentor. Le vocabulaire "
            "des notes doit être expliqué avec les mots des notes.\n\n"
            "Le champ `contenu` fait 120-180 mots en Markdown. `points_cles` "
            "liste 3 idées à retenir, toutes issues des notes. `quiz` teste le "
            "point clé (4 choix A/B/C/D préfixés, ex. 'A) ...', une seule bonne "
            "réponse, plus une brève explication). `question_ouverte` est une "
            "question de RAPPEL ACTIF à laquelle l'apprenant répond de mémoire, "
            "portant sur les notes. Remplis schema_mermaid UNIQUEMENT si un "
            "schéma apporte un vrai plus pédagogique à CE sujet, avec des "
            "éléments tirés exclusivement des notes (sinon chaîne vide)."
        )
    else:
        prompt = (
            f"Certification visée : {cert_titre}\n"
            f"Module : {module_titre}\n"
            f"Sujet précis de cette leçon (n°{position + 1}/{total}) : {sujet}\n\n"
            "Rédige la leçon. Le champ `contenu` fait 120-180 mots en Markdown. "
            "`points_cles` liste 3 idées à retenir. `quiz` teste le point clé "
            "(4 choix A/B/C/D préfixés, ex. 'A) ...', une seule bonne réponse, "
            "plus une brève explication). `question_ouverte` est une question de "
            "RAPPEL ACTIF à laquelle l'apprenant répond de mémoire, avec ses mots. "
            "Remplis schema_mermaid UNIQUEMENT si un schéma apporte un vrai "
            "plus pédagogique à CE sujet (sinon chaîne vide)."
        )
    client = _client()
    response = client.chat.complete(
        model=MODEL,
        max_tokens=8000,  # thinking du modèle consomme des tokens : plafond large, coût = usage réel
        messages=[
            {"role": "system", "content": NEURO_SYSTEM},
            {"role": "user", "content": prompt},
        ],
        response_format={
            "type": "json_schema",
            "json_schema": {"name": "lecon", "schema": LESSON_SCHEMA, "strict": True},
        },
    )
    return json.loads(_texte(response))


def evaluer_reponse(sujet, question, reponse_attendue, reponse_user):
    """
    Évalue la réponse libre de l'apprenant comme un mentor : correct/score +
    feedback détaillé + conseil de mémorisation.
    """
    prompt = (
        f"Sujet : {sujet}\n"
        f"Question posée : {question}\n"
        f"Éléments attendus dans une bonne réponse : {reponse_attendue}\n\n"
        f"Réponse de l'apprenant : \"{reponse_user}\"\n\n"
        "Évalue le fond. `score` entre 0 et 1 (0=hors sujet, 1=maîtrisé). "
        "`correct` vrai si score >= 0.6. `feedback` reconnaît le juste puis "
        "corrige le manque. `conseil` donne un moyen concret de mieux retenir."
    )
    client = _client()
    response = client.chat.complete(
        model=MODEL,
        max_tokens=4096,  # idem
        messages=[
            {"role": "system", "content": EVAL_SYSTEM},
            {"role": "user", "content": prompt},
        ],
        response_format={
            "type": "json_schema",
            "json_schema": {"name": "evaluation", "schema": EVAL_SCHEMA, "strict": True},
        },
    )
    return json.loads(_texte(response))


# --------------------------------------------------
# Exercice de rappel actif : format varié (QCM, cas, fiche)
# --------------------------------------------------
RECALL_SYSTEM = (
    "Tu es un mentor expert pour un adulte motivé, avec un TDAH, en français. "
    "Tu prépares l'exercice de RAPPEL ACTIF qui suit une leçon : tu produis "
    "le contenu, l'apprenant réagit (coche, choisit ou répond très court). "
    "Ton exercice porte UNIQUEMENT sur la leçon fournie : n'introduis aucun "
    "fait, terme ou exemple absent de son contenu.\n"
    "RÈGLES D'HONNÊTETÉ (non négociables) :\n"
    "• N'invente rien. Un champ qui ne s'applique pas au format demandé reste "
    "vide : liste vide, chaîne vide, et reponse = \"A\" si le format n'est pas "
    "le QCM.\n"
    "• Les distracteurs et affirmations fausses doivent être plausibles mais "
    "manifestement faux au vu de la leçon — jamais piégeux sur un détail ambigu.\n"
    "• Court, concret, ton dynamique."
)

RECALL_SCHEMA = {
    "type": "object",
    "properties": {
        "format": {"type": "string", "enum": ["qcm", "cas", "fiche"]},
        "enonce": {"type": "string"},
        "choix": {"type": "array", "items": {"type": "string"}},
        "reponse": {"type": "string", "enum": ["A", "B", "C", "D"]},
        "attendu": {"type": "string"},
        "explication": {"type": "string"},
        "points": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "texte": {"type": "string"},
                    "correct": {"type": "boolean"},
                },
                "required": ["texte", "correct"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["format", "enonce", "choix", "reponse", "attendu", "explication", "points"],
    "additionalProperties": False,
}

_RECALL_CONSIGNES = {
    "qcm": (
        "Format QCM : enonce = une question de rappel sur la leçon ; "
        "choix = 4 propositions préfixées 'A) ', 'B) ', 'C) ', 'D) ' ; "
        "reponse = la lettre de la seule bonne réponse ; explication = "
        "pourquoi (1-2 phrases) ; attendu = \"\" ; points = []."
    ),
    "cas": (
        "Format CAS PRATIQUE : enonce = une situation concrète en 2-3 phrases, "
        "terminée par une question ; attendu = les éléments attendus dans une "
        "bonne réponse, séparés par ' ; ' ; explication = la résolution modèle "
        "en 3-4 phrases ; choix = [] ; reponse = \"A\" ; points = []."
    ),
    "fiche": (
        "Format FICHE À VALIDER : points = 5 affirmations d'une ligne portant "
        "sur la leçon, dont exactement 1 ou 2 fausses mais plausibles "
        "(correct = false), les autres vraies (correct = true) ; enonce = la "
        "consigne donnée à l'apprenant ; explication = une phrase de rappel du "
        "point essentiel de la leçon ; choix = [] ; reponse = \"A\" ; attendu = \"\"."
    ),
}


def generer_exercice_recall(sujet, titre_lecon, points_cles, fmt):
    """
    Génère l'exercice de rappel actif de fin de leçon dans le format demandé
    ("qcm", "cas" ou "fiche"). Le mentor produit le contenu, l'apprenant
    réagit (coche, choisit, répond court) ; la fiche finale est enregistrée
    côté serveur quel que soit le format. Basé uniquement sur la leçon.
    """
    if fmt not in _RECALL_CONSIGNES:
        raise ValueError(f"Format de rappel inconnu : {fmt}")
    prompt = (
        f"Leçon : {titre_lecon}\n"
        f"Sujet : {sujet}\n"
        "Points clés de la leçon :\n"
        + "\n".join(f"- {p}" for p in points_cles)
        + "\n\n"
        + _RECALL_CONSIGNES[fmt]
        + f"\n\nLe champ format doit valoir \"{fmt}\"."
    )
    client = _client()
    response = client.chat.complete(
        model=MODEL,
        max_tokens=4096,
        messages=[
            {"role": "system", "content": RECALL_SYSTEM},
            {"role": "user", "content": prompt},
        ],
        response_format={
            "type": "json_schema",
            "json_schema": {"name": "rappel", "schema": RECALL_SCHEMA, "strict": True},
        },
    )
    exo = json.loads(_texte(response))
    exo["format"] = fmt  # le format demandé prime sur ce que renvoie le modèle
    return exo


PLAN_SYSTEM = (
    "Tu es un concepteur de formations pour adultes, dont des personnes TDAH. "
    "Tu transformes une demande libre en plan de formation réaliste et serein.\n"
    "• Le plan doit être ATTEIGNABLE : 3 à 4 modules maximum, 3 à 4 sujets par module.\n"
    "• Progression logique du plus simple au plus avancé.\n"
    "• Chaque sujet est une phrase précise et autonome (on doit pouvoir "
    "enseigner ce point en une leçon courte).\n"
    "• `titre` court avec un emoji ; `description` en une phrase, ton positif.\n\n"
    "RÈGLES D'HONNÊTETÉ (non négociables) :\n"
    "• Si la demande est vague, propose quand même un plan raisonnable en "
    "commençant par les fondamentaux.\n"
    "• Si la demande est irréaliste (apprendre \"tout\" d'un vaste domaine), "
    "concentre le plan sur un sous-ensemble cohérent et utile, sans promettre "
    "l'impossible.\n"
    "• N'invente pas de prérequis, outils ou certifications qui n'existent pas ; "
    "en cas de doute, reste sur des notions générales vérifiables."
)

PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "titre": {"type": "string"},
        "description": {"type": "string"},
        "modules": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "titre": {"type": "string"},
                    "sujets": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["titre", "sujets"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["titre", "description", "modules"],
    "additionalProperties": False,
}


NOTES_PLAN_SYSTEM = (
    "Tu es un concepteur de formations pour adultes, dont des personnes TDAH. "
    "Tu transformes les NOTES PERSONNELLES d'un apprenant en plan de formation.\n"
    "• Le plan doit être ATTEIGNABLE : 3 à 4 modules maximum, 3 à 4 sujets par module.\n"
    "• Progression logique du plus simple au plus avancé, dans l'esprit des notes.\n"
    "• Chaque sujet est une phrase précise et autonome, REFORMULÉE à partir du "
    "contenu des notes (on doit pouvoir enseigner ce point en une leçon courte).\n\n"
    "RÈGLES D'HONNÊTETÉ (non négociables) :\n"
    "• Chaque sujet doit venir du contenu fourni : n'ajoute AUCUN sujet, notion "
    "ou outil absent des notes, même pour « compléter » logiquement.\n"
    "• Si les notes sont trop minces pour un plan complet, propose moins de "
    "modules plutôt que d'inventer.\n"
    "• `titre` court avec un emoji, reflétant le thème des notes ; "
    "`description` en une phrase, ton positif."
)


def proposer_plan(demande, notes=None):
    """
    Transforme une demande libre (« je veux apprendre X ») en plan de
    formation (titre, description, modules de sujets). Rien n'est sauvegardé
    ici : c'est l'apprenant qui valide le plan côté web.

    Si `notes` est fourni, le plan est construit UNIQUEMENT à partir de ce
    contenu personnel ; `demande` sert alors d'indication d'intention
    (facultative).
    """
    if notes:
        prompt = (
            "NOTES DE L'APPRENANT :\n"
            "---\n"
            f"{notes}\n"
            "---\n\n"
            + (f"Intention de l'apprenant : \"{demande}\"\n\n" if demande else "")
            + "Construis le plan de formation correspondant, uniquement à partir "
            "des notes ci-dessus. Réponds en français."
        )
        system = NOTES_PLAN_SYSTEM
    else:
        prompt = (
            f"Demande de l'apprenant : \"{demande}\"\n\n"
            "Propose le plan de formation correspondant. Réponds en français."
        )
        system = PLAN_SYSTEM
    client = _client()
    response = client.chat.complete(
        model=MODEL,
        max_tokens=6000,  # idem
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
        response_format={
            "type": "json_schema",
            "json_schema": {"name": "plan", "schema": PLAN_SCHEMA, "strict": True},
        },
    )
    return json.loads(_texte(response))


# --------------------------------------------------
# Contrôle des notes : audit + traduction (avant formation)
# --------------------------------------------------
AUDIT_SCHEMA = {
    "type": "object",
    "properties": {
        "langue": {"type": "string"},
        "resume": {"type": "string"},
        "avis": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "gravite": {
                        "type": "string",
                        "enum": ["erreur", "incoherence", "obsolete", "doute", "info"],
                    },
                    "extrait": {"type": "string"},
                    "commentaire": {"type": "string"},
                },
                "required": ["gravite", "extrait", "commentaire"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["langue", "resume", "avis"],
    "additionalProperties": False,
}

AUDIT_SYSTEM = (
    "Tu es un relecteur technique rigoureux et honnête. On te donne les notes "
    "personnelles d'un apprenant qui vont servir de SEULE base à une formation. "
    "Ta mission : les relire AVANT, pour que des erreurs ne soient pas enseignées. "
    "Cherche :\n"
    "• ERREUR : fait manifestement faux (commande, syntaxe, définition, chiffre).\n"
    "• INCOHERENCE : les notes se contredisent d'un passage à l'autre.\n"
    "• OBSOLETE : contenu daté (vieille version d'un outil, procédure dépassée, "
    "fonction retirée) — précise ce qui a changé si tu le sais avec certitude.\n"
    "• DOUTE : point que tu ne peux pas vérifier avec certitude.\n"
    "• INFO : remarque utile sans être un problème (prérequis manquant, angle mort).\n\n"
    "RÈGLES D'HONNÊTETÉ (non négociables) :\n"
    "• Ne JAMAIS inventer une erreur : des notes saines sont un résultat valide "
    "et attendu. En leur absence, `avis` est une liste vide.\n"
    "• Chaque avis cite un `extrait` court, MOT POUR MOT tiré des notes.\n"
    "• Si tu n'es pas certain, gravité « doute » et dis-le dans `commentaire`.\n"
    "• `langue` = code de la langue dominante des notes (fr, en, nl…).\n"
    "• `resume` : 1-2 phrases en français sur la couverture des notes.\n"
    "• `commentaire` en français, concret et actionnable."
)


def auditer_notes(notes):
    """
    Relit les notes de l'apprenant avant d'en faire une formation :
    erreurs factuelles, incohérences, obsolescence, points douteux.
    Retourne {langue, resume, avis[]}. Liste vide = notes saines.
    """
    prompt = (
        "NOTES À RELIRE :\n"
        "---\n"
        f"{notes}\n"
        "---\n\n"
        "Relis ces notes comme un relecteur technique. Liste les problèmes "
        "réels ; s'il n'y en a pas, renvoie une liste `avis` vide."
    )
    client = _client()
    response = client.chat.complete(
        model=MODEL,
        max_tokens=6000,
        messages=[
            {"role": "system", "content": AUDIT_SYSTEM},
            {"role": "user", "content": prompt},
        ],
        response_format={
            "type": "json_schema",
            "json_schema": {"name": "audit", "schema": AUDIT_SCHEMA, "strict": True},
        },
    )
    return json.loads(_texte(response))


def traduire_notes(notes):
    """
    Traduit les notes en français (ex. PDF de cours en anglais).
    Traduction fidèle : rien d'ajouté, rien de retiré.
    """
    client = _client()
    response = client.chat.complete(
        model=MODEL,
        max_tokens=8000,
        messages=[
            {
                "role": "system",
                "content": (
                    "Tu es un traducteur professionnel. Traduis le texte "
                    "fourni en français, fidèlement : n'ajoute rien, ne "
                    "résume pas, ne supprime rien. Conserve la structure "
                    "(paragraphes, listes, titres) et les termes techniques "
                    "— garde l'original entre parenthèses quand le terme "
                    "anglais est d'usage courant. Réponds uniquement avec la "
                    "traduction, sans commentaire."
                ),
            },
            {"role": "user", "content": notes},
        ],
    )
    return _texte(response)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    lecon = generer_lecon(
        "Certification Claude (Anthropic)",
        "Les modèles Claude",
        "La famille de modèles Claude : Opus, Sonnet, Haiku",
        0,
        6,
    )
    print(json.dumps(lecon, indent=2, ensure_ascii=False))
