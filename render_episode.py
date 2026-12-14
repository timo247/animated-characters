#!/usr/bin/env python3
"""
render_episode.py
-----------------
Genere une video d'episode a partir d'un fichier de settings JSON.

Usage:
    python render_episode.py --settings episodes/episodes-settings/episode-settings.json
    python render_episode.py --settings ... --preview      # rendu rapide, demi-resolution

Systeme de coordonnees :
    Toutes les positions (x, y) = coin superieur gauche, convention Figma.

Hierarchie de scaling :
    scale_final_overlay = char_scale x overlay_scale x anim_cfg["eye_layers"|"mouth"|"pupils"]["scale"]

Assets yeux / bouche / pupilles par type d'animation :
    idle        -> positions/{N}/idles/eyes/{EMOTION}/
                   positions/{N}/idles/mouths/{EMOTION}/
    transitions -> positions/{N}/transitions/eyes/{EMOTION}/
                   positions/{N}/transitions/mouths/{EMOTION}/
    moves       -> positions/{N}/moves/eyes/{EMOTION}/
                   positions/{N}/moves/mouths/{EMOTION}/

Structure des calques oculaires (dans eyes/{EMOTION}/) :
    FULL.png          -> blanc de l'oeil, toujours present
    PUPILS.png        -> pupille, positionnee via pupils_anchor + offset + gaze
    UPPER-EYELID.png  -> paupiere superieure
    LOWER-EYELID.png  -> paupiere inferieure

Composition selon l'etat oculaire (blink sequence) :
    OPEN.png      -> FULL + PUPILS
    HALF-OPEN.png -> FULL + PUPILS + UPPER-EYELID
    CLOSED.png    -> FULL + PUPILS + UPPER-EYELID + LOWER-EYELID

Tous les calques (sauf PUPILS) partagent le meme anchor que eye_layers.
PUPILS est positionne via pupils.anchor (relatif a eye_layers.anchor) + offset + gaze.

Machine a etats :
    idle --> transition_out --> move --> transition_in --> idle

Changement de position :
    Ajouter "to_position_id": N dans un move pour que le personnage passe
    a la position N apres la transition_in. Les assets (sprites, yeux, bouche)
    et la configuration (blink, idle_viseme) sont rechargees automatiquement.

Flip X par phase :
    flip_x peut etre un booleen (legacy) ou un dict :
      { "idle_before": bool, "move": bool, "idle_after": bool }

Audio :
    Le champ optionnel "audio" de l'episode permet de fournir une piste
    audio a muxer avec la video rendue. Absent (ou --mute), l'episode est
    rendu muet.

Camera (zoom / pan) :
    Le champ optionnel "camera" de l'episode permet d'animer un zoom et/ou
    un deplacement du cadre au-dessus de la composition (fond + personnages).
    Chaque keyframe de "timeline" est un CUT a "at_second", sauf si elle
    definit "start_second" : la transition est alors progressive, de
    start_second a at_second. Voir build_camera_sequence() / apply_camera()
    pour le format.

    Elements fixes a l'ecran (independants de la camera) :
        Un element de "decors" (texte ou image) accepte "camera_fixed": true.
        Il est alors colle APRES la camera (et apres les overlays) : il ne
        zoome ni ne bouge avec elle (logo, titre fixe, filigrane...).
        "screen_position" est alors exprimee dans le repere de la video de
        sortie (resolution "output", pas le monde) ; "align": "center" centre
        sur la largeur de sortie. "effects", "active_window" et
        "movement_timeline" fonctionnent comme d'habitude. Voir
        _paste_decor_fixed().

Emotion timeline :
    Le champ optionnel "emotion_timeline" d'un personnage (dans episode
    ["characters"][i]) permet de faire varier les emotions (yeux/bouche)
    au cours de l'episode. Voir build_emotion_sequence() pour le format.

Mode de boucle des idles de décors :
    Dans decors/{decor_id}/decor-settings.json, la clé optionnelle
    "idle"."loop_mode" choisit l'ordre de lecture des frames idle :
      "ping_pong" (defaut) -> [0,1,2,3][2,1] en boucle
      "loop"               -> [0,1,2,3][0,1,2,3] en boucle
    Voir build_decor_idle_sequence().

Décors temporises et effets (intro, etc.) :
    Chaque element de "decors" accepte deux champs optionnels :

      "active_window": { "start_second": 0, "duration_seconds": 3 }
        Limite l'affichage du décor a cette fenetre de temps (au lieu
        d'etre visible sur toute la duree de l'episode). Voir
        resolve_decor_window().

      "effects": [ { "type": "scale"|"fade"|"slide", ... }, ... ]
        Anime l'apparition/disparition du décor pendant sa fenetre
        active (zoom, fondu, glissement). Voir build_decor_effect_sequence().

      "movement_timeline": [ { "at_second": 0, "x": .., "y": .. }, ... ]
        Deplacement continu (interpole lineairement) du décor au cours de
        l'episode — un décor peut ainsi traverser l'ecran, pas seulement
        rester fixe. "at_second" est relatif au DEBUT DE L'EPISODE (comme
        camera/gaze_timeline), PAS au debut de la fenetre active du décor
        (contrairement a "effects", qui eux sont relatifs a cette fenetre).
        Avant la 1ere keyframe / apres la derniere, la position est tenue.
        Sans "movement_timeline", comportement inchange : le décor reste a
        "screen_position". Un décor "type": "text" avec "align": "center"
        ignore le x de "movement_timeline" (il reste centre horizontalement)
        mais suit son y. Voir build_decor_position_sequence(). Se combine
        avec "effects" : les deux s'additionnent (slide est un offset relatif
        a la position courante, animee ou non).

    Un décor peut aussi etre du texte plutot qu'un sprite image, via
    "type": "text" (defaut "image") — utile pour un titre/texte d'intro
    qui reutilise le meme mecanisme de fenetre/effets. Voir
    render_text_sprite().

Statics (personnages statiques, bulles d'emotion, icones, props...) :
    Categorie "statics" (episode["statics"]) : sous-ensemble des décors,
    mais avec une position (comme un personnage) et plusieurs idles
    nommes possibles (statics/{static_id}/static-settings.json). Pas de
    yeux/bouche, pas de moves/transitions, boucle idle toujours simple et
    reguliere (pas de ping-pong, pas de pause_seconds aleatoire — c'est la
    difference avec un décor). Le passage d'un idle/position a un autre se
    fait par cut instantane via "segments". Voir build_static_timeline().

    Duree d'apparition (duree de vie) :
        Comme un décor, un element de episode["statics"] accepte un
        "active_window": { "start_second": 0, "duration_seconds": 3 }
        optionnel, qui limite son affichage a cette fenetre de temps au
        lieu de toute la duree de l'episode. Voir resolve_decor_window().

    Effets :
        Comme un décor, un static accepte "effects": [ { "type":
        "scale"|"fade"|"slide", ... }, ... ] — meme format, memes valeurs par
        defaut et meme semantique que pour les décors (voir
        build_decor_effect_sequence()) : "start_second" relatif au DEBUT de
        la fenetre active du static (ou de l'episode sans "active_window"),
        zoom centre sur le sprite, fondu, glissement en pixels. Les effets
        s'appliquent par-dessus la pose courante (segments inclus). Typique
        pour une bulle d'emotion : fade in + petit scale pop a l'apparition.

    Duree du loop d'idle :
        Dans statics/{static_id}/static-settings.json, chaque idle accepte,
        en plus (ou a la place) de "fps", un "duration_seconds" optionnel :
        la duree d'un cycle complet de la boucle, en secondes (ex: 2.0).
        Prioritaire sur "fps" si les deux sont presents — fps est alors
        deduit du nombre de frames pour que le cycle dure exactement ce
        temps-la.

    Pauses de session (pause_before / pause_after) :
        Une "session" = l'affichage continu d'un idle : un element de
        episode["statics"] (limite a son "active_window"), ou chacun de ses
        "segments". Deux durees optionnelles, en secondes :
          "pause_before" : static fige sur la 1ere frame avant la 1ere serie.
          "pause_after"  : static fige sur la derniere frame apres la derniere
                           serie.
        Definies par idle dans static-settings.json, surchargeables dans
        l'episode sur le static ou sur un segment. Priorite :
        segment > static de l'episode > idle du static-settings.json.
        Les pauses sont prises DANS la duree de la session (aucun decalage des
        timings). "pause_seconds" reste la pause ENTRE les series.
        - "pause_before" defini (meme a 0) : il remplace la pause initiale
          issue de "pause_seconds".
        - "pause_after_frame" : frame sur laquelle le static est fige pendant
          "pause_after". Index dans la liste "frames" de l'idle (0 = 1ere,
          -1 = derniere, defaut) ou nom de fichier ("3.png"). Meme niveaux de
          surcharge que "pause_after".
        - "pause_after" > 0 : seules les series completes sont jouees, la pause
          finale peut donc etre plus longue que demande. Si meme la 1ere serie
          ne rentre pas, elle est coupee.
        Sans ces deux champs, le rendu est inchange.

Overlays (voile grisé + particules) :
    Le champ optionnel "overlays" de l'episode (liste) superpose a la video
    un voile de couleur semi-transparent (blanc par defaut) avec fondu
    d'entree et de sortie, pendant une fenetre definie, plus des particules
    circulaires grises qui derivent lentement. Applique APRES la camera, par-
    dessus tout. Voir build_overlays() pour le format.

Visemes :
    Le champ optionnel "visemes" de l'episode permet de fournir le fichier
    de timeline de visemes sans passer par --visemes en ligne de commande.
    Voir resolve_visemes_path() pour le format accepte. --visemes en ligne
    de commande reste prioritaire s'il est fourni.

Performance :
    - Cache des sprites : chaque image est lue, convertie et transformee
      (scale/flip/rotation) une seule fois (load_rgba / load_transformed).
    - Cache des personnages composes (LRU borne) : le sprite final
      (base + yeux + bouche) est reutilise tant que la combinaison
      etat / clignement / vizeme / regard ne change pas.
    - Cache du "fond + décors de fond" : les décors situes derriere tous
      les autres elements sont composes une fois par combinaison de frames
      (LRU borne) au lieu d'etre recolles a chaque frame.
    - Les frames sont envoyees a ffmpeg par un pipe (rgb24 brut) : plus de
      PNG ecrits sur disque puis relus. --keep-frames sauvegarde toujours
      les PNG (compression legere) dans episodes/videos/frames_debug.
    - La composition se fait en RGB (le fond est opaque).
    - Les elements entierement hors cadre ne sont pas colles.
    - --preview : demi-resolution + ffmpeg ultrafast/crf 28, pour iterer vite.
"""

import argparse
import json
import random
import subprocess
import sys
import tempfile
from collections import OrderedDict
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

PROJECT_ROOT         = Path(__file__).parent.resolve()
EPISODES_IMAGES_DIR  = PROJECT_ROOT / "episodes" / "images"
EPISODES_AUDIO_DIR   = PROJECT_ROOT / "episodes" / "audio"
EPISODES_VISEMES_DIR = PROJECT_ROOT / "episodes" / "visemes-timeline"
CHARACTERS_DIR       = PROJECT_ROOT / "characters"
DECORS_DIR           = PROJECT_ROOT / "decors"
STATICS_DIR          = PROJECT_ROOT / "statics"
FONTS_DIR            = PROJECT_ROOT / "fonts"
DEFAULT_OUTPUT_DIR   = PROJECT_ROOT / "episodes" / "videos"

# Layer par defaut (profondeur de composition) quand "layer" n'est pas
# precise sur un personnage / decor dans l'episode. Plus la valeur est
# BASSE, plus l'element est dessine tard, donc au premier plan (logique
# inversee façon "distance a la camera" : 0 = tout devant). Les
# personnages sont par defaut devant tous les decors ; deux elements de
# meme layer sont dessines dans leur ordre d'apparition dans l'episode.
DEFAULT_CHARACTER_LAYER = 0
DEFAULT_STATIC_LAYER    = 50
DEFAULT_DECOR_LAYER     = 100
# Un décor "text" (titre/texte d'intro, etc.) est par defaut devant TOUT
# (personnages inclus), sauf "layer" explicite sur le décor.
DEFAULT_TEXT_DECOR_LAYER = -10

# Modes de boucle acceptes pour les idles de décors ("idle"."loop_mode"
# dans decor-settings.json).
DECOR_LOOP_PING_PONG = "ping_pong"
DECOR_LOOP_LOOP      = "loop"
DECOR_LOOP_MODES     = (DECOR_LOOP_PING_PONG, DECOR_LOOP_LOOP)

IDLE           = "idle"
TRANSITION_OUT = "transition_out"
MOVE           = "move"
TRANSITION_IN  = "transition_in"

STATE_TO_ANIM_KEY = {
    IDLE:           "idle",
    TRANSITION_OUT: "transitions",
    MOVE:           "moves",
    TRANSITION_IN:  "transitions",
}

STATE_TO_BASE_DIR = {
    IDLE:           "idles",
    TRANSITION_OUT: "transitions",
    MOVE:           "moves",
    TRANSITION_IN:  "transitions",
}

# Fichiers de calques oculaires
EYE_LAYER_FILES = {
    "full":         "FULL.png",
    "pupils":       "PUPILS.png",
    "upper_eyelid": "UPPER-EYELID.png",
    "lower_eyelid": "LOWER-EYELID.png",
}

# Calques a dessiner selon l'etat oculaire (ordre de composition)
EYE_STATE_LAYERS = {
    "OPEN.png":      ["full", "pupils"],
    "HALF-OPEN.png": ["full", "pupils", "upper_eyelid"],
    "CLOSED.png":    ["full", "pupils", "upper_eyelid", "lower_eyelid"],
}

# Tailles maximales des caches (nombre d'entrees). A reduire si la RAM manque.
SPRITE_CACHE_MAX    = 1024   # sprites charges / transformes
COMPOSITE_CACHE_MAX = 256    # personnages composes (base + yeux + bouche)
LEAD_CACHE_MAX      = 24     # frames "fond + décors de fond" (taille monde)


# ---------------------------------------------------------------------------
# Caches de sprites
# ---------------------------------------------------------------------------

@lru_cache(maxsize=4096)
def _exists(path_str):
    """Existence d'un fichier, mise en cache (evite un appel disque par frame)."""
    return Path(path_str).exists()


@lru_cache(maxsize=SPRITE_CACHE_MAX)
def load_rgba(path_str):
    """Lit une image et la convertit en RGBA, une seule fois par fichier."""
    return Image.open(path_str).convert("RGBA")


def _offscreen(px, py, w, h, world_w, world_h):
    """True si le rectangle (px, py, w, h) est entierement hors du canvas monde."""
    return px + w <= 0 or py + h <= 0 or px >= world_w or py >= world_h


# ---------------------------------------------------------------------------
# Chargement des configs
# ---------------------------------------------------------------------------

def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)

def load_episode_settings(settings_path):
    path = Path(settings_path)
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    if not path.exists():
        sys.exit(f"[ERREUR] Fichier de settings introuvable : {path}")
    return load_json(path)

def load_character_settings(character_id):
    path = CHARACTERS_DIR / character_id / "character-settings.json"
    if not path.exists():
        sys.exit(f"[ERREUR] character-settings.json introuvable : {path}")
    return load_json(path)

def load_decor_settings(decor_id):
    path = DECORS_DIR / decor_id / "decor-settings.json"
    if not path.exists():
        sys.exit(f"[ERREUR] decor-settings.json introuvable : {path}")
    return load_json(path)

def load_static_settings(static_id):
    path = STATICS_DIR / static_id / "static-settings.json"
    if not path.exists():
        sys.exit(f"[ERREUR] static-settings.json introuvable : {path}")
    return load_json(path)


def render_text_sprite(text_cfg):
    """
    Construit le sprite RGBA d'un décor "type": "text" a partir de son texte
    et de sa config de police (text_cfg = l'element décor complet).

    Le sprite est recadre au plus juste sur le texte (bounding box). Comme
    pour un décor image, "screen_position" reste le coin superieur gauche
    de ce sprite (convention Figma, cf. en-tete du fichier) — c'est
    apply_decor_effects() qui en deduit ensuite le centre pour ancrer le
    zoom/fondu/glissement.

    text_cfg :
        "text"  : contenu (peut contenir "\\n" pour plusieurs lignes)
        "font"  : { "file": <ttf relatif a FONTS_DIR ou chemin absolu>,
                    "size": <px, defaut 48>,
                    "color": [r, g, b, a] (defaut blanc opaque) }
    """
    text     = text_cfg["text"]
    font_cfg = text_cfg.get("font", {})
    size     = int(font_cfg.get("size", 48))
    color    = tuple(font_cfg.get("color", [255, 255, 255, 255]))
    font_file = font_cfg.get("file")

    if font_file:
        font_path = Path(font_file)
        if not font_path.is_absolute():
            font_path = FONTS_DIR / font_file
        if not font_path.exists():
            sys.exit(f"[ERREUR] Police introuvable : {font_path}")
        font = ImageFont.truetype(str(font_path), size)
    else:
        # Police par defaut Pillow (bitmap) : bof en qualite, mais evite de
        # planter si aucune police n'est fournie. Prefer toujours "font.file".
        try:
            font = ImageFont.load_default(size=size)
        except TypeError:
            font = ImageFont.load_default()

    pad = 4  # marge anti-clipping (jambages, antialiasing)
    tmp  = Image.new("RGBA", (1, 1))
    draw = ImageDraw.Draw(tmp)
    bbox = draw.multiline_textbbox((0, 0), text, font=font, align="center")
    w = int(round((bbox[2] - bbox[0]) + pad * 2))
    h = int(round((bbox[3] - bbox[1]) + pad * 2))

    img  = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.multiline_text((pad - bbox[0], pad - bbox[1]), text, font=font,
                         fill=color, align="center")
    return img


def resolve_decor_window(decor_cfg, total_frames, fps):
    """
    Renvoie (frame_start, frame_end) : intervalle [frame_start, frame_end)
    pendant lequel le décor est actif (visible).

    Sans "active_window" sur le décor -> actif sur toute la duree de
    l'episode (comportement historique, inchange).

    "active_window": { "start_second": <defaut 0>, "duration_seconds": <requis> }
    """
    window = decor_cfg.get("active_window")
    if not window:
        return 0, total_frames
    start_s = float(window.get("start_second", 0))
    dur_s   = float(window["duration_seconds"])
    f_start = max(0, int(round(start_s * fps)))
    f_end   = min(total_frames, int(round((start_s + dur_s) * fps)))
    return f_start, f_end


def _ease(t, easing):
    if easing == "ease_out_cubic":
        return 1 - (1 - t) ** 3
    if easing == "ease_in_cubic":
        return t ** 3
    if easing == "smoothstep":
        return t * t * (3 - 2 * t)
    return t  # "linear" / valeur inconnue


# ---------------------------------------------------------------------------
# Overlays (voile grisé + particules)
# ---------------------------------------------------------------------------

def build_overlay_fade_sequence(overlay_cfg, frame_start, frame_end, fps):
    """
    Facteur de fondu (0.0 -> 1.0) pour chaque frame ACTIVE de l'overlay
    (index relatif a frame_start). Rampe d'entree "fade_in_seconds" (defaut
    1.0), plateau, rampe de sortie "fade_out_seconds" (defaut 1.0).

    Si fade_in + fade_out depassent la duree de la fenetre, les deux sont
    reduits proportionnellement. "easing" : meme valeurs que les effets de
    décor ("linear" defaut, "ease_out_cubic", "ease_in_cubic",
    "smoothstep").
    """
    n = max(0, frame_end - frame_start)
    if n == 0:
        return []

    easing = overlay_cfg.get("easing", "linear")
    fade_in  = max(0.0, float(overlay_cfg.get("fade_in_seconds", 1.0))) * fps
    fade_out = max(0.0, float(overlay_cfg.get("fade_out_seconds", 1.0))) * fps
    if fade_in + fade_out > n:
        ratio = n / (fade_in + fade_out)
        fade_in  *= ratio
        fade_out *= ratio

    seq = []
    for i in range(n):
        k = 1.0
        if fade_in > 0 and i < fade_in:
            k = min(k, _ease(i / fade_in, easing))
        if fade_out > 0 and i >= n - fade_out:
            k = min(k, _ease((n - i) / fade_out, easing))
        seq.append(max(0.0, min(1.0, k)))
    return seq


def build_overlay_particles(particles_cfg, out_w, out_h, px_scale):
    """
    Genere (de maniere deterministe, via "seed") les particules circulaires
    d'un overlay. Toutes les tailles / vitesses du JSON sont exprimees dans
    la resolution de sortie d'origine (ex: 1920 de large) et multipliees par
    px_scale (= largeur de sortie reelle / largeur d'origine, donc 0.5 en
    --preview) pour rester proportionnelles.

    "particles" :
        count       defaut 40
        min_radius  defaut 8    max_radius  defaut 60     (px)
        min_gray    defaut 140  max_gray    defaut 225    (0-255, nuance du gris)
        opacity     defaut 0.6  (opacite max d'une particule, 0-1 ; chaque
                                 particule tire un facteur entre 0.5 et 1.0)
        speed       defaut 25   (px/s, vitesse moyenne de derive)
        seed        defaut 1
    """
    if not particles_cfg:
        return []
    count = int(particles_cfg.get("count", 40))
    if count <= 0:
        return []

    rng      = random.Random(int(particles_cfg.get("seed", 1)))  # RNG local : ne perturbe pas random global (clignements)
    r_min    = float(particles_cfg.get("min_radius", 8))
    r_max    = max(r_min, float(particles_cfg.get("max_radius", 60)))
    g_min    = int(particles_cfg.get("min_gray", 140))
    g_max    = max(g_min, int(particles_cfg.get("max_gray", 225)))
    opacity  = max(0.0, min(1.0, float(particles_cfg.get("opacity", 0.6))))
    speed    = float(particles_cfg.get("speed", 25))

    import math
    particles = []
    for _ in range(count):
        radius = rng.uniform(r_min, r_max) * px_scale
        angle  = rng.uniform(0, 2 * math.pi)
        spd    = speed * rng.uniform(0.5, 1.5) * px_scale
        particles.append({
            "x0":      rng.uniform(0, out_w),
            "y0":      rng.uniform(0, out_h),
            "vx":      math.cos(angle) * spd,
            "vy":      math.sin(angle) * spd,
            "d":       max(2, int(round(radius * 2))),
            "gray":    rng.randint(g_min, g_max),
            "opacity": opacity * rng.uniform(0.5, 1.0),
            # leger balancement sinusoidal pour un mouvement organique
            "amp":     rng.uniform(5, 25) * px_scale,
            "freq":    rng.uniform(0.05, 0.2),
            "phase":   rng.uniform(0, 2 * math.pi),
        })
    return particles


@lru_cache(maxsize=512)
def _particle_mask(diameter, alpha_q):
    """
    Masque "L" anti-aliase d'un disque (supersampling x4), alpha_q = opacite
    quantifiee sur 0..64. Mis en cache : ne jamais modifier en place.
    """
    ss   = 4
    disc = Image.new("L", (diameter * ss, diameter * ss), 0)
    ImageDraw.Draw(disc).ellipse((0, 0, diameter * ss - 1, diameter * ss - 1), fill=255)
    disc = disc.resize((diameter, diameter), Image.LANCZOS)
    return disc.point(lambda p: p * alpha_q // 64)


def build_overlays(overlays_cfg, total_frames, fps, out_w, out_h, ref_w):
    """
    Precalcule les overlays de episode["overlays"] (liste, appliques dans
    l'ordre, par-dessus tout — y compris apres la camera).

    Format d'un overlay :
        {
          "id": "narration",
          "active_window": { "start_second": 12, "duration_seconds": 6 },  # absent = tout l'episode
          "color": [255, 255, 255],     # defaut blanc
          "opacity": 0.55,              # opacite max du voile (0-1), defaut 0.5
          "fade_in_seconds": 1.0,       # defaut 1.0
          "fade_out_seconds": 1.0,      # defaut 1.0
          "easing": "linear",           # cf. build_overlay_fade_sequence()
          "particles": { ... }          # optionnel, cf. build_overlay_particles()
        }
    """
    result = []
    px_scale = out_w / ref_w if ref_w else 1.0
    for cfg in overlays_cfg or []:
        f_start, f_end = resolve_decor_window(cfg, total_frames, fps)
        color = tuple(int(c) for c in cfg.get("color", [255, 255, 255])[:3])
        result.append({
            "cfg":         cfg,
            "frame_start": f_start,
            "frame_end":   f_end,
            "fade_seq":    build_overlay_fade_sequence(cfg, f_start, f_end, fps),
            "opacity":     max(0.0, min(1.0, float(cfg.get("opacity", 0.5)))),
            "solid":       Image.new("RGB", (out_w, out_h), color),
            "particles":   build_overlay_particles(cfg.get("particles"), out_w, out_h, px_scale),
        })
    return result


def apply_overlay(frame, ov, f, fps):
    """
    Applique l'overlay `ov` (cf. build_overlays()) a la frame f. Renvoie la
    frame (nouvelle image si le voile est applique, sinon la meme).
    Travaille a la resolution de sortie, apres la camera : le voile et les
    particules ne zooment donc pas avec elle.
    """
    f_start, f_end = ov["frame_start"], ov["frame_end"]
    if not (f_start <= f < f_end):
        return frame
    k = ov["fade_seq"][f - f_start]
    if k <= 0.0:
        return frame

    veil = ov["opacity"] * k
    if veil > 0.0:
        frame = Image.blend(frame, ov["solid"], veil)

    if ov["particles"]:
        import math
        t = (f - f_start) / fps
        w, h = frame.size
        for p in ov["particles"]:
            q = round(p["opacity"] * k * 64)
            if q <= 0:
                continue
            d = p["d"]
            # derive lineaire + balancement, avec rebouclage aux bords
            x = p["x0"] + p["vx"] * t + p["amp"] * math.sin(2 * math.pi * p["freq"] * t + p["phase"])
            y = p["y0"] + p["vy"] * t + p["amp"] * math.cos(2 * math.pi * p["freq"] * t + p["phase"])
            x = int(round(x % (w + d))) - d
            y = int(round(y % (h + d))) - d
            g = p["gray"]
            frame.paste((g, g, g), (x, y, x + d, y + d), _particle_mask(d, q))
    return frame


def build_decor_effect_sequence(effects_cfg, frame_start, frame_end, fps):
    """
    Precalcule, pour chaque frame ACTIVE d'un décor (index relatif a
    frame_start, de 0 a frame_end-frame_start-1), le quadruplet
    (scale_mult, opacity, dx, dy) resultant de la combinaison de tous les
    effets définis sur ce décor.

    Chaque effet (dict dans "effects") :
      "type"             : "scale" | "fade" | "slide"
      "axis"             : "x" | "y"  (uniquement pour "slide", defaut "x")
      "start_second"     : defaut 0 — relatif au DEBUT de la fenetre active
                            du décor (pas au debut de l'episode)
      "duration_seconds" : defaut = duree totale de la fenetre active
      "from" / "to"      : valeurs de depart / arrivee
                              scale -> multiplicateur (1.0 = taille normale
                                       du décor telle que définie par "scale")
                              fade  -> opacite, 0.0 (invisible) a 1.0 (opaque)
                              slide -> decalage en pixels par rapport a
                                       "screen_position"
      "easing"           : "linear" (defaut) | "ease_out_cubic" | "ease_in_cubic"

    Avant le debut de l'effet -> valeur "from" tenue.
    Apres la fin de l'effet   -> valeur "to" tenue (jusqu'a la fin de la
    fenetre active du décor ; l'effet ne repart jamais en arriere seul —
    pour un aller-retour, definir deux effets avec des fenetres successives).

    Plusieurs effets du meme type se cumulent (scale multiplie, fade
    multiplie, slide s'additionne).
    """
    n = max(0, frame_end - frame_start)
    if not effects_cfg or n == 0:
        return [(1.0, 1.0, 0.0, 0.0)] * n

    window_duration = n / fps if fps else 0.0
    scale_seq   = [1.0] * n
    opacity_seq = [1.0] * n
    dx_seq      = [0.0] * n
    dy_seq      = [0.0] * n

    for eff in effects_cfg:
        etype   = eff["type"]
        start_s = float(eff.get("start_second", 0))
        dur_s   = float(eff.get("duration_seconds", window_duration))
        default_from = 0.0 if etype in ("fade", "slide") else 1.0
        v_from  = float(eff.get("from", default_from))
        v_to    = float(eff.get("to", 1.0 if etype != "slide" else 0.0))
        easing  = eff.get("easing", "linear")
        axis    = eff.get("axis", "x")

        f_eff_start = int(round(start_s * fps))
        f_eff_end   = int(round((start_s + dur_s) * fps))

        for i in range(n):
            if i <= f_eff_start:
                t_raw = 0.0
            elif i >= f_eff_end:
                t_raw = 1.0
            else:
                t_raw = (i - f_eff_start) / max(f_eff_end - f_eff_start, 1)
            t   = _ease(t_raw, easing)
            val = v_from + (v_to - v_from) * t

            if etype == "scale":
                scale_seq[i] *= val
            elif etype == "fade":
                opacity_seq[i] *= val
            elif etype == "slide":
                if axis == "y":
                    dy_seq[i] += val
                else:
                    dx_seq[i] += val
            else:
                sys.exit(f"[ERREUR] Type d'effet décor inconnu : '{etype}'")

    return list(zip(scale_seq, opacity_seq, dx_seq, dy_seq))


def apply_decor_effects(sprite_base, screen_x, screen_y, scale_mult, opacity, dx, dy):
    """
    Applique (scale_mult, opacity, dx, dy) — cf. build_decor_effect_sequence()
    — a un sprite décor deja transforme (scale/flip/rotation "statiques" du
    décor appliques). L'ancrage du scale se fait sur le CENTRE du sprite de
    base (screen_x/y + moitie de sa taille), pas sur son coin, pour un
    zoom-in/out visuellement centre plutot qu'un zoom depuis le coin.

    Renvoie (sprite_final, paste_x, paste_y). Sans effet (scale_mult=1,
    opacity=1, dx=dy=0), le resultat est identique au paste top-left
    d'origine (screen_x, screen_y) — retro-compatible.

    Ne modifie jamais sprite_base (il peut etre partage via le cache de
    sprites) : toute modification se fait sur une copie.
    """
    base_w, base_h = sprite_base.size

    if scale_mult != 1.0:
        w = max(1, round(base_w * scale_mult))
        h = max(1, round(base_h * scale_mult))
        sprite = sprite_base.resize((w, h), Image.LANCZOS)
    else:
        sprite = sprite_base

    if opacity < 1.0:
        opacity = max(0.0, opacity)
        alpha = sprite.split()[3].point(lambda p: int(p * opacity))
        sprite = sprite.copy()
        sprite.putalpha(alpha)

    cx = screen_x + base_w / 2
    cy = screen_y + base_h / 2
    paste_x = round(cx - sprite.width / 2 + dx)
    paste_y = round(cy - sprite.height / 2 + dy)
    return sprite, paste_x, paste_y


def build_decor_position_sequence(screen_position, movement_timeline, total_frames, fps):
    """
    Retourne une liste de total_frames tuples (x, y) : la position du décor
    (coin superieur gauche, avant effets) a chaque frame.

    Meme logique que build_gaze_sequence() :

    Priorite :
      1. movement_timeline : keyframes { "at_second", "x", "y" } interpolees
         LINEAIREMENT (deplacement continu, pas un cut) — triees automatiquement
         par at_second.
      2. screen_position : position statique (comportement historique, inchange)

    "at_second" est relatif au DEBUT DE L'EPISODE (comme camera/gaze_timeline),
    PAS au debut de la fenetre active du décor ("active_window") — a la
    difference de "effects" qui sont, eux, relatifs au debut de la fenetre.
    Un décor hors de sa fenetre active n'est de toute façon pas dessine
    (cf. resolve_decor_window() / _paste_decor()), donc ce choix ne change
    rien a ce qu'on voit, seulement a quoi "at_second" fait reference quand
    on ecrit le JSON.

    Avant la premiere keyframe -> position tenue a la valeur de cette
    premiere keyframe. Apres la derniere -> tenue a sa valeur. Sans
    movement_timeline -> screen_position tenue sur toute la duree
    (comportement identique a avant l'ajout de cette feature).
    """
    static_x = float(screen_position.get("x", 0))
    static_y = float(screen_position.get("y", 0))

    if not movement_timeline:
        return [(static_x, static_y)] * total_frames

    seq = [(static_x, static_y)] * total_frames
    kf  = sorted(movement_timeline, key=lambda k: k["at_second"])

    first   = kf[0]
    f_first = int(first["at_second"] * fps)
    x0, y0  = float(first["x"]), float(first["y"])
    for f in range(0, min(f_first, total_frames)):
        seq[f] = (x0, y0)

    for i, k in enumerate(kf):
        f_start = int(k["at_second"] * fps)
        x0, y0  = float(k["x"]), float(k["y"])
        if i + 1 < len(kf):
            nxt    = kf[i + 1]
            f_end  = int(nxt["at_second"] * fps)
            x1, y1 = float(nxt["x"]), float(nxt["y"])
            for f in range(f_start, min(f_end, total_frames)):
                t = (f - f_start) / max(f_end - f_start - 1, 1)
                seq[f] = (x0 + (x1 - x0) * t, y0 + (y1 - y0) * t)
        else:
            for f in range(f_start, total_frames):
                seq[f] = (x0, y0)

    return seq


# ---------------------------------------------------------------------------
# Audio
# ---------------------------------------------------------------------------

def resolve_audio_path(audio_cfg):
    """
    Resout le chemin du fichier audio a partir du champ "audio" de l'episode.

    Formats acceptes :
        "audio": "episode-001.mp3"                -> resolu depuis episodes/audio/
        "audio": "episodes/audio/episode-001.mp3"  -> chemin relatif au projet
        "audio": "/abs/path/episode-001.mp3"       -> chemin absolu, utilise tel quel
        "audio": { "file": "episode-001.mp3" }     -> equivalent a la forme string

    Retourne None si audio_cfg est absent/vide (episode muet).
    """
    if not audio_cfg:
        return None

    if isinstance(audio_cfg, str):
        filename = audio_cfg
    elif isinstance(audio_cfg, dict):
        filename = audio_cfg.get("file")
    else:
        filename = None

    if not filename:
        return None

    path = Path(filename)
    if not path.is_absolute():
        candidate = EPISODES_AUDIO_DIR / filename
        path = candidate if candidate.exists() else (PROJECT_ROOT / filename)

    if not path.exists():
        sys.exit(f"[ERREUR] Fichier audio introuvable : {path}")

    return path


# ---------------------------------------------------------------------------
# Visemes
# ---------------------------------------------------------------------------

def resolve_visemes_path(visemes_cfg):
    """
    Resout le chemin du fichier visemes a partir du champ "visemes" de
    l'episode (meme logique que resolve_audio_path()).

    Formats acceptes :
        "visemes": "episode-001.json"                              -> resolu
            depuis episodes/visemes-timeline/
        "visemes": "episodes/visemes-timeline/episode-001.json"     -> chemin
            relatif au projet
        "visemes": "/abs/path/episode-001.json"                     -> chemin
            absolu, utilise tel quel
        "visemes": { "file": "episode-001.json" }                   -> equivalent
            a la forme string

    Retourne None si visemes_cfg est absent/vide.
    """
    if not visemes_cfg:
        return None

    if isinstance(visemes_cfg, str):
        filename = visemes_cfg
    elif isinstance(visemes_cfg, dict):
        filename = visemes_cfg.get("file")
    else:
        filename = None

    if not filename:
        return None

    path = Path(filename)
    if not path.is_absolute():
        candidate = EPISODES_VISEMES_DIR / filename
        path = candidate if candidate.exists() else (PROJECT_ROOT / filename)

    if not path.exists():
        sys.exit(f"[ERREUR] Fichier visemes introuvable : {path}")

    return path


# ---------------------------------------------------------------------------
# Flip X par phase
# ---------------------------------------------------------------------------

def resolve_flip_x(flip_cfg, phase):
    """
    flip_cfg : bool (legacy) ou dict {idle_before, move, idle_after}
    phase    : "idle_before" | "move" | "idle_after"
    """
    if isinstance(flip_cfg, bool):
        return flip_cfg
    if isinstance(flip_cfg, dict):
        return bool(flip_cfg.get(phase, False))
    return False


# ---------------------------------------------------------------------------
# Chemins d'assets
# ---------------------------------------------------------------------------

def pos_dir(character_id, position):
    return CHARACTERS_DIR / character_id / "positions" / str(position)

def decor_frame_path(decor_id, color, filename):
    """
    Chemin vers un sprite de décor.
    decors/{decor_id}/idles/{COLOR}/{filename}

    Un décor n'a ni positions ni transitions/moves — uniquement un idle,
    et une variante par couleur (a la place de l'emotion des personnages).
    """
    return DECORS_DIR / decor_id / "idles" / color / filename

def static_frame_path(static_id, idle_name, color, filename):
    """
    Chemin vers un sprite de personnage statique.
    statics/{static_id}/idles/{idle_name}/{COLOR}/{filename}

    Comme un décor, un personnage statique n'a ni transitions ni moves,
    et une variante par couleur. A la difference d'un décor, il peut avoir
    plusieurs idles nommes (ex: "sitting", "standing") et une position
    (géré au niveau de l'episode, cf. build_static_timeline()).
    """
    return STATICS_DIR / static_id / "idles" / idle_name / color / filename

def eye_layer_path(character_id, position, state, emotion, layer_filename):
    """
    Chemin vers un calque oculaire individuel.
    positions/{N}/{idles|transitions|moves}/eyes/{EMOTION}/{layer_filename}
    """
    base   = pos_dir(character_id, position)
    subdir = STATE_TO_BASE_DIR[state]
    return base / subdir / "eyes" / emotion / layer_filename

def mouth_img_path(character_id, position, state, emotion, filename):
    base = pos_dir(character_id, position)
    if state == IDLE:
        return base / "idles" / "mouths" / emotion / filename
    elif state in (TRANSITION_OUT, TRANSITION_IN):
        return base / "transitions" / "mouths" / emotion / filename
    else:
        return base / "moves" / "mouths" / emotion / filename


# ---------------------------------------------------------------------------
# Sequences temporelles
# ---------------------------------------------------------------------------

def build_eye_sequence(blink_cfg, total_frames, fps):
    """
    Sequence des fichiers yeux frame par frame (clignement aleatoire).
    Retourne une liste de noms de fichier (ex: "OPEN.png", "HALF-OPEN.png"...)
    qui determine quels calques sont composes pour chaque frame.
    """
    open_file = blink_cfg["sequence"][0]
    interval  = blink_cfg["interval_seconds"]
    jitter    = blink_cfg.get("interval_jitter_seconds", 1.0)
    seq       = blink_cfg["sequence"]
    frame_dur = blink_cfg["frame_duration_seconds"]

    eye_seq = [open_file] * total_frames
    t = interval + random.uniform(-jitter, jitter)
    while True:
        start = int(t * fps)
        if start >= total_frames:
            break
        for i, ef in enumerate(seq):
            f = start + int(i * frame_dur * fps)
            if f < total_frames:
                eye_seq[f] = ef
        t += interval + random.uniform(-jitter, jitter)
    return eye_seq

def build_mouth_sequence(idle_viseme, total_frames, fps, viseme_timeline=None):
    seq = [idle_viseme] * total_frames
    if not viseme_timeline:
        return seq
    for entry in viseme_timeline:
        frame_start = int(entry["start"] * fps)
        frame_end   = min(int(entry["end"] * fps) + 1, total_frames)
        viseme_file = entry["viseme"] + ".png"
        for f in range(frame_start, frame_end):
            seq[f] = viseme_file
    return seq

def build_gaze_sequence(gaze_cfg, gaze_timeline, total_frames, fps):
    """
    Retourne une liste de total_frames tuples (offset_x, offset_y).

    Priorite :
      1. gaze_timeline : keyframes { "at_second", "x", "y" } interpoles lineairement
      2. gaze          : dict statique { "x", "y" }
      3. (0, 0)

    x positif = regard a droite, y positif = regard en bas.
    L'inversion pour le flip est geree dans composite_character.
    """
    static_x = int(gaze_cfg.get("x", 0)) if gaze_cfg else 0
    static_y = int(gaze_cfg.get("y", 0)) if gaze_cfg else 0

    if not gaze_timeline:
        return [(static_x, static_y)] * total_frames

    seq = [(static_x, static_y)] * total_frames
    kf  = sorted(gaze_timeline, key=lambda k: k["at_second"])

    for i, k in enumerate(kf):
        f_start = int(k["at_second"] * fps)
        x0, y0  = int(k["x"]), int(k["y"])
        if i + 1 < len(kf):
            f_end  = int(kf[i + 1]["at_second"] * fps)
            x1, y1 = int(kf[i + 1]["x"]), int(kf[i + 1]["y"])
            for f in range(f_start, min(f_end, total_frames)):
                t = (f - f_start) / max(f_end - f_start - 1, 1)
                seq[f] = (round(x0 + (x1 - x0) * t), round(y0 + (y1 - y0) * t))
        else:
            for f in range(f_start, total_frames):
                seq[f] = (x0, y0)

    return seq


def build_emotion_sequence(default_eyes, default_mouth, emotion_timeline, total_frames, fps):
    """
    Retourne une liste de total_frames dicts { "eyes": <emotion>, "mouth": <emotion> }.

    emotion_timeline : liste de keyframes { "at_second", "eyes"?, "mouth"? },
    triees automatiquement par at_second. Chaque keyframe peut ne definir que
    "eyes" OU "mouth" (le champ omis conserve sa derniere valeur active).

    Contrairement a gaze/camera, il n'y a PAS d'interpolation : l'emotion
    bascule net a "at_second" et reste tenue jusqu'a la keyframe suivante
    (comportement "switch discret", comme viseme_timeline).

    Avant la premiere keyframe -> emotions par defaut du personnage
    (char_cfg["emotions"]["eyes"|"mouth"]).

    emotion_timeline absent/vide -> emotions par defaut tenues sur toute la duree.
    """
    if not emotion_timeline:
        return [{"eyes": default_eyes, "mouth": default_mouth}] * total_frames

    seq = [None] * total_frames
    kf  = sorted(emotion_timeline, key=lambda k: k["at_second"])

    cur_eyes, cur_mouth = default_eyes, default_mouth
    idx = 0
    for f in range(total_frames):
        t = f / fps
        while idx < len(kf) and kf[idx]["at_second"] <= t:
            cur_eyes  = kf[idx].get("eyes",  cur_eyes)
            cur_mouth = kf[idx].get("mouth", cur_mouth)
            idx += 1
        seq[f] = {"eyes": cur_eyes, "mouth": cur_mouth}

    return seq


def build_decor_idle_sequence(frames, fps_cfg, total_frames, video_fps,
                              pause_cfg=None, loop_mode=DECOR_LOOP_PING_PONG):
    """
    Sequence idle frame par frame pour un décor.

    loop_mode ("idle"."loop_mode" dans decor-settings.json) :
      "ping_pong" (defaut) -> cycle [0,1,2,3,2,1] : la derniere frame et la
                              frame 0 ne sont pas repetees au retour
                              (comportement historique, inchange).
      "loop"               -> cycle [0,1,2,3] : retour direct de la derniere
                              frame a la frame 0.

    Sans pause_cfg (ou pause_cfg absent du decor-settings.json) : le cycle
    tourne en continu — le décor est constamment en mouvement.

    Avec pause_cfg = {"min": secondes, "max": secondes} : le décor reste
    immobile sur sa premiere frame ("frames[0]") pendant une duree aleatoire
    tiree entre min et max, puis joue une fois le cycle complet (ce qui le
    ramene naturellement a sa frame de depart en "ping_pong" ; en "loop",
    il rejoue 0..N puis reprend la pose de la frame 0 pendant l'attente),
    avant de repartir sur une nouvelle attente aleatoire. Se repete jusqu'a
    la fin de l'episode.

    Utilisee aussi pour les personnages statiques (cf. build_static_timeline()) :
    loop_mode force a DECOR_LOOP_LOOP (jamais de ping-pong), mais pause_cfg y
    est accepte comme pour un décor — avec min==max pour une pause fixe et
    reguliere, ou min!=max pour une pause aleatoire comme pour un décor.
    """
    hold = max(1, round(video_fps / fps_cfg))

    if loop_mode == DECOR_LOOP_LOOP:
        cycle = list(frames)
    elif loop_mode == DECOR_LOOP_PING_PONG:
        cycle = frames + frames[-2:0:-1]
    else:
        sys.exit(f"[ERREUR] loop_mode décor inconnu : '{loop_mode}' "
                 f"(attendu : {' ou '.join(DECOR_LOOP_MODES)})")

    if not pause_cfg:
        seq = []
        idx, ctr = 0, 0
        for _ in range(total_frames):
            seq.append(cycle[idx % len(cycle)])
            ctr += 1
            if ctr >= hold:
                ctr = 0
                idx += 1
        return seq

    pause_min = float(pause_cfg.get("min", 3.0))
    pause_max = float(pause_cfg.get("max", pause_min))

    seq = [frames[0]] * total_frames
    t = random.uniform(pause_min, pause_max)
    while True:
        start = int(t * video_fps)
        if start >= total_frames:
            break
        idx, ctr, f = 0, 0, start
        while idx < len(cycle) and f < total_frames:
            seq[f] = cycle[idx]
            ctr += 1
            if ctr >= hold:
                ctr = 0
                idx += 1
            f += 1
        anim_duration_seconds = (len(cycle) * hold) / video_fps
        t = (start / video_fps) + anim_duration_seconds + random.uniform(pause_min, pause_max)

    return seq


def build_static_session_sequence(frames, fps_cfg, n_frames, video_fps,
                                  pause_cfg=None, pause_before=None,
                                  pause_after=None, after_frame=None):
    """
    Sequence idle d'UNE session de static avec pause_before / pause_after
    (cf. docstring du module). None = champ non defini.
    """
    hold      = max(1, round(video_fps / fps_cfg))
    cycle_len = len(frames) * hold

    def random_pause():
        if not pause_cfg:
            return 0
        p_min = float(pause_cfg.get("min", 3.0))
        p_max = float(pause_cfg.get("max", p_min))
        return int(random.uniform(p_min, p_max) * video_fps)

    n_after = min(n_frames, round((pause_after or 0) * video_fps))
    limit   = n_frames - n_after          # aucune serie au-dela
    start   = round(pause_before * video_fps) if pause_before is not None else random_pause()

    seq = [frames[0]] * n_frames
    played_end = None
    while start < limit:
        if n_after and played_end is not None and start + cycle_len > limit:
            break                         # pas de serie tronquee avant pause_after
        length = min(cycle_len, limit - start)
        for i in range(length):
            seq[start + i] = frames[i // hold]
        played_end = start + length
        start = played_end + random_pause()

    if n_after and played_end is not None:
        seq[played_end:] = [after_frame or frames[-1]] * (n_frames - played_end)
    return seq


def build_static_timeline(static_cfg, total_frames, fps):
    """
    Sequence frame par frame de position/idle pour un personnage statique.

    Format episode["statics"][i] :
        Sans changement de position/idle en cours d'episode :
            { "static": "...", "color": "...", "idle": "sitting",
              "screen_position": {"x":.., "y":..}, "scale": 1.0,
              "flip_x": false, "layer": .. }

        Avec plusieurs positions/idles ("segments", cut instantane, pas
        d'interpolation ni de transition — c'est la difference avec les
        moves des personnages) :
            { "static": "...", "color": "...", "layer": ..,
              "segments": [
                { "idle": "sitting",  "at_second": 0, "screen_position": {...}, "scale": 1.0, "flip_x": false },
                { "idle": "standing", "at_second": 5, "screen_position": {...}, "scale": 1.0, "flip_x": true  }
              ] }

    "at_second" du premier segment est optionnel (defaut 0). Chaque segment
    reste actif jusqu'au "at_second" du suivant, ou jusqu'a la fin de
    l'episode pour le dernier.

    Retourne une liste de total_frames dicts { "idle", "x", "y", "scale", "flip_x",
    "pause_before", "pause_after", "pause_after_frame" } (un meme dict par segment).
    """
    if "segments" in static_cfg:
        segments = sorted(static_cfg["segments"], key=lambda s: s.get("at_second", 0))
    else:
        segments = [{
            "idle":            static_cfg["idle"],
            "at_second":       0,
            "screen_position": static_cfg["screen_position"],
            "scale":           static_cfg.get("scale", 1.0),
            "flip_x":          static_cfg.get("flip_x", False),
        }]

    timeline = [None] * total_frames
    for i, seg in enumerate(segments):
        f_start = max(0, min(int(seg.get("at_second", 0) * fps), total_frames))
        if i + 1 < len(segments):
            f_end = max(f_start, min(int(segments[i + 1].get("at_second", 0) * fps), total_frames))
        else:
            f_end = total_frames

        entry = {
            "idle":   seg["idle"],
            "x":      seg["screen_position"]["x"],
            "y":      seg["screen_position"]["y"],
            "scale":  float(seg.get("scale", 1.0)),
            "flip_x": bool(seg.get("flip_x", False)),
            # Surcharges de pause : segment, sinon static de l'episode
            "pause_before": seg.get("pause_before", static_cfg.get("pause_before")),
            "pause_after":  seg.get("pause_after", static_cfg.get("pause_after")),
            "pause_after_frame": seg.get("pause_after_frame", static_cfg.get("pause_after_frame")),
        }
        for f in range(f_start, f_end):
            timeline[f] = entry

    # Si le premier segment ne demarre pas a at_second=0, on tient sa pose
    # sur les frames precedentes (comportement analogue a fill_idle_positions).
    first_entry = timeline[next((f for f in range(total_frames) if timeline[f] is not None), 0)]
    for f in range(total_frames):
        if timeline[f] is None:
            timeline[f] = first_entry
    return timeline


# ---------------------------------------------------------------------------
# Camera (zoom / pan)
# ---------------------------------------------------------------------------

def build_camera_sequence(camera_cfg, total_frames, fps, world_w, world_h):
    """
    Retourne une liste de total_frames tuples (zoom, cx, cy).

    Format episode["camera"] :
        {
          "zoom": 1.0, "x": <world_w/2>, "y": <world_h/2>,   # valeurs statiques
          "timeline": [
            { "at_second": 0,  "zoom": 1.0, "x": 960, "y": 540 },
            { "at_second": 90, "start_second": 88, "zoom": 1.8, "x": 700, "y": 400 },
            { "at_second": 95, "zoom": 1.0, "x": 960, "y": 540 },
          ]
        }

    Chaque keyframe (sauf la premiere, tenue des la frame 0) :
      - sans "start_second" : le cadrage precedent est tenu, puis CUT
        instantane vers ce cadrage a "at_second" ;
      - avec "start_second" (< at_second) : le cadrage precedent est tenu
        jusqu'a "start_second", puis transition lineaire qui atteint ce
        cadrage a "at_second", tenu ensuite jusqu'a la keyframe suivante.

    - zoom=1.0 -> cadre normal (tout le canvas "monde" visible si world == output).
    - zoom>1.0 -> zoom avant (cadre plus etroit, recadre + agrandi).
    - zoom<1.0 -> zoom arriere (cadre plus large ; necessite un world_resolution
      superieur a la resolution de sortie pour reveler du contenu supplementaire).
    - (x, y) = centre du cadre camera, en coordonnees "monde" (mêmes coordonnees
      que screen_position / moves des personnages).
    - "timeline" absente -> valeurs statiques (zoom/x/y) tenues sur toute la duree.
    """
    default_zoom = float(camera_cfg.get("zoom", 1.0)) if camera_cfg else 1.0
    default_x    = float(camera_cfg.get("x", world_w / 2)) if camera_cfg else world_w / 2
    default_y    = float(camera_cfg.get("y", world_h / 2)) if camera_cfg else world_h / 2

    timeline = camera_cfg.get("timeline") if camera_cfg else None
    if not timeline:
        return [(default_zoom, default_x, default_y)] * total_frames

    def vals(k):
        return (float(k.get("zoom", default_zoom)),
                float(k.get("x",    default_x)),
                float(k.get("y",    default_y)))

    kf   = sorted(timeline, key=lambda k: k["at_second"])
    prev = vals(kf[0])
    seq  = [prev] * total_frames          # 1ere keyframe tenue des le debut

    prev_f_end = 0
    for k in kf[1:]:
        cur   = vals(k)
        f_end = max(0, min(int(k["at_second"] * fps), total_frames))

        # Cut de base : ce cadrage est tenu a partir de at_second
        for f in range(f_end, total_frames):
            seq[f] = cur

        # Transition progressive uniquement si start_second est defini
        start_s = k.get("start_second")
        if start_s is not None and float(start_s) < k["at_second"]:
            f_start = max(int(float(start_s) * fps), prev_f_end)
            for f in range(f_start, f_end):
                t = (f - f_start) / max(f_end - f_start - 1, 1)
                seq[f] = (
                    prev[0] + (cur[0] - prev[0]) * t,
                    prev[1] + (cur[1] - prev[1]) * t,
                    prev[2] + (cur[2] - prev[2]) * t,
                )

        prev, prev_f_end = cur, f_end

    return seq


def apply_camera(frame, zoom, cx, cy, world_w, world_h, out_w, out_h):
    """
    Recadre `frame` (canvas "monde", deja compose : fond + personnages) selon
    le zoom/centre camera, puis redimensionne a la resolution de sortie.

    zoom<=0 est protege (clamp a une valeur minuscule) pour eviter une division
    par zero / un cadre inverse.

    Le cadre est ensuite clampe pour ne jamais depasser les bords du canvas
    monde tant que la fenetre demandee (crop_w x crop_h) tient dedans ; si elle
    est plus grande que le canvas (dezoom au-dela du monde disponible), elle
    est centree et les zones hors-canvas restent noires.
    """
    zoom = max(zoom, 0.01)
    crop_w = world_w / zoom
    crop_h = world_h / zoom

    left = cx - crop_w / 2
    top  = cy - crop_h / 2

    if crop_w <= world_w:
        left = max(0, min(left, world_w - crop_w))
    else:
        left = -(crop_w - world_w) / 2

    if crop_h <= world_h:
        top = max(0, min(top, world_h - crop_h))
    else:
        top = -(crop_h - world_h) / 2

    right  = left + crop_w
    bottom = top + crop_h

    cropped = frame.crop((round(left), round(top), round(right), round(bottom)))
    return cropped.resize((out_w, out_h), Image.LANCZOS)


# ---------------------------------------------------------------------------
# Machine a etats
# ---------------------------------------------------------------------------

def _normalize_segments(mv, current_position):
    """
    Normalise un move en liste de segments canoniques :
      { "position", "from_x", "from_y", "to_x", "to_y", "duration_seconds", "flip_x" }

    "duration_seconds" vaut None si non defini — le calcul de la duree naturelle
    (longueur de la sequence moves du character-settings / move_fps) est fait
    dans build_move_timeline ou char_settings est disponible.

    Supporte deux syntaxes :
      - Nouvelle : mv["segments"] = [ { position, from, to, duration_seconds }, ... ]
      - Legacy   : mv avec from_position / to_position / move_duration_seconds / to_position_id
    """
    if "segments" in mv:
        result = []
        for seg in mv["segments"]:
            result.append({
                "position":         seg["position"],
                "from_x":           seg["from"]["x"],
                "from_y":           seg["from"]["y"],
                "to_x":             seg["to"]["x"],
                "to_y":             seg["to"]["y"],
                "duration_seconds": seg.get("duration_seconds", None),
                "flip_x":           seg.get("flip_x", None),
                "reverse":          seg.get("reverse", False),
                "skip_transition":  seg.get("skip_transition", False),
                "gaze_invert_x":    seg.get("gaze_invert_x", None),
                "gaze_invert_y":    seg.get("gaze_invert_y", None),
                "gaze":             seg.get("gaze", None),
            })
        return result
    else:
        return [{
            "position":         current_position,
            "from_x":           mv["from_position"]["x"],
            "from_y":           mv["from_position"]["y"],
            "to_x":             mv["to_position"]["x"],
            "to_y":             mv["to_position"]["y"],
            "duration_seconds": mv.get("move_duration_seconds", None),
            "flip_x":           mv.get("flip_x", None),
            "reverse":          False,
            "skip_transition":  False,
            "gaze_invert_x":    None,
            "gaze_invert_y":    None,
            "gaze":             mv.get("gaze", None),
        }]


def _natural_move_duration(pos_cfg_seg, m_fps, video_fps):
    """
    Duree naturelle du move = exactement N frames moves x m_hold frames vidéo.
    Calculee en frames vidéo pour eviter les erreurs d'arrondi float.

    Exemple : 4 frames moves, m_fps=10, video_fps=24
              m_hold = round(24/10) = 2
              duree = 4 * 2 = 8 frames vidéo = 8/24 s
    """
    move_frames = pos_cfg_seg["moves"]["frames"]
    m_hold = max(1, round(video_fps / m_fps))
    return len(move_frames) * m_hold  # en frames vidéo entières


def build_move_timeline(moves_cfg, total_frames, fps, char_settings, position):
    """
    Retourne une liste de total_frames dicts :
      { "state", "sprite", "x", "y", "flip_phase", "position", "_positioned" }

    Supporte la syntaxe "segments" (nouvelle) et l'ancienne syntaxe
    from_position/to_position/to_position_id (legacy).

    Pour chaque segment :
        transition_out (assets position du segment)
        -> move (lerp from -> to)
        -> transition_in (assets position du segment)
        -> [segment suivant ou idle final]

    flip_phase : "idle_before" | "move" | "idle_after"
    """
    pos_cfg      = char_settings["positions"][str(position)]
    idle_frames  = pos_cfg["idle"]["frames"]
    idle_fps_cfg = pos_cfg["idle"].get("fps", 8)

    timeline = [
        {"state": IDLE, "sprite": None, "x": 0, "y": 0,
         "flip_phase": "idle_before", "position": position, "_positioned": False}
        for _ in range(total_frames)
    ]

    # Remplissage idle initial (position de depart)
    idle_hold      = max(1, round(fps / idle_fps_cfg))
    idle_ping_pong = idle_frames + idle_frames[-2:0:-1]
    idx, ctr = 0, 0
    for f in range(total_frames):
        timeline[f]["sprite"] = idle_ping_pong[idx % len(idle_ping_pong)]
        ctr += 1
        if ctr >= idle_hold:
            ctr = 0
            idx += 1

    if not moves_cfg:
        return timeline

    current_position = position

    for mv in sorted(moves_cfg, key=lambda m: m["at_second"]):
        # FPS globaux au move
        t_fps_global = mv.get("transition_fps", None)
        m_fps_global = mv.get("move_fps",       None)

        segments = _normalize_segments(mv, current_position)
        f        = int(mv["at_second"] * fps)

        for seg_idx, seg in enumerate(segments):
            seg_pos   = seg["position"]
            from_x    = seg["from_x"]
            from_y    = seg["from_y"]
            to_x      = seg["to_x"]
            to_y      = seg["to_y"]
            seg_flip_x      = seg["flip_x"]
            reverse         = seg.get("reverse", False)
            skip_transition = seg.get("skip_transition", False)
            seg_gaze_inv_x  = seg.get("gaze_invert_x", None)
            seg_gaze_inv_y  = seg.get("gaze_invert_y", None)
            seg_gaze        = seg.get("gaze", None)

            pos_cfg_seg      = char_settings["positions"][str(seg_pos)]
            trans_frames_seg = pos_cfg_seg["transitions"]["frames"]
            move_frames_seg  = pos_cfg_seg["moves"]["frames"]

            # Inverser les sequences si reverse=True
            if reverse:
                trans_out_seq = list(reversed(trans_frames_seg))
                move_seq_base = list(reversed(move_frames_seg))
                trans_in_seq  = list(trans_frames_seg)
            else:
                trans_out_seq = list(trans_frames_seg)
                move_seq_base = list(move_frames_seg)
                trans_in_seq  = list(reversed(trans_frames_seg))

            t_fps = t_fps_global if t_fps_global is not None else pos_cfg_seg["transitions"].get("fps", 8)
            m_fps = m_fps_global if m_fps_global is not None else pos_cfg_seg["moves"].get("fps", 10)
            t_hold = max(1, round(fps / t_fps))
            m_hold = max(1, round(fps / m_fps))

            # Duree du move : explicite (secondes) ou naturelle (frames vidéo exactes)
            if seg["duration_seconds"] is not None:
                move_dur_f = max(1, int(seg["duration_seconds"] * fps))
            else:
                move_dur_f = _natural_move_duration(pos_cfg_seg, m_fps, fps)

            # --- Transition out ---
            if not skip_transition:
                for tf in trans_out_seq:
                    for _ in range(t_hold):
                        if f >= total_frames:
                            break
                        timeline[f] = {
                            "state":          TRANSITION_OUT,
                            "sprite":         tf,
                            "x":              from_x,
                            "y":              from_y,
                            "flip_phase":     "move",
                            "position":       seg_pos,
                            "seg_flip_x":     seg_flip_x,
                            "seg_gaze_inv_x": seg_gaze_inv_x,
                            "seg_gaze_inv_y": seg_gaze_inv_y,
                            "seg_gaze":       seg_gaze,
                            "_positioned":    True,
                        }
                        f += 1

            # --- Move (lerp from -> to) ---
            if move_dur_f > 0:
                mi, mc = 0, 0
                for mf in range(move_dur_f):
                    if f >= total_frames:
                        break
                    t_lerp = mf / max(move_dur_f - 1, 1)
                    timeline[f] = {
                        "state":          MOVE,
                        "sprite":         move_seq_base[mi % len(move_seq_base)],
                        "x":              round(from_x + (to_x - from_x) * t_lerp),
                        "y":              round(from_y + (to_y - from_y) * t_lerp),
                        "flip_phase":     "move",
                        "position":       seg_pos,
                        "seg_flip_x":     seg_flip_x,
                        "seg_gaze_inv_x": seg_gaze_inv_x,
                        "seg_gaze_inv_y": seg_gaze_inv_y,
                        "seg_gaze":       seg_gaze,
                        "_positioned":    True,
                    }
                    mc += 1
                    if mc >= m_hold:
                        mc = 0
                        mi += 1
                    f += 1

            # --- Transition in (dernier segment uniquement) ---
            is_last_seg = (seg_idx == len(segments) - 1)
            if is_last_seg and not skip_transition:
                for tf in trans_in_seq:
                    for _ in range(t_hold):
                        if f >= total_frames:
                            break
                        timeline[f] = {
                            "state":          TRANSITION_IN,
                            "sprite":         tf,
                            "x":              to_x,
                            "y":              to_y,
                            "flip_phase":     "move",
                            "position":       seg_pos,
                            "seg_flip_x":     seg_flip_x,
                            "seg_gaze_inv_x": seg_gaze_inv_x,
                            "seg_gaze_inv_y": seg_gaze_inv_y,
                            "seg_gaze":       seg_gaze,
                            "_positioned":    True,
                        }
                        f += 1

            current_position = seg_pos

        # --- Idle final apres tous les segments ---
        last_seg        = segments[-1]
        final_pos       = last_seg["position"]
        final_x         = last_seg["to_x"]
        final_y         = last_seg["to_y"]
        final_reverse   = last_seg.get("reverse", False)
        final_flip_x    = last_seg.get("flip_x", None)
        # NB: le "gaze" (et gaze_invert_x/y) d'un segment ne s'applique QUE
        # pendant que ce segment joue (transition_out/move/transition_in,
        # assigne plus haut). Une fois l'idle_after entame, on ne le fige
        # plus dans le temps : on laisse seg_gaze/seg_gaze_inv_x/y a None
        # pour que le gaze de l'episode (statique "gaze" ou "gaze_timeline")
        # reprenne la main. Sans ca, un segment definissant "gaze" geait
        # cette valeur pour le reste de l'episode (ou jusqu'au prochain
        # move), masquant silencieusement tout gaze_timeline sur cette
        # fenetre — cf. discussion "changements de regard sans effet".
        pos_cfg_final = char_settings["positions"][str(final_pos)]
        idle_frames_f = pos_cfg_final["idle"]["frames"]
        idle_fps_f    = pos_cfg_final["idle"].get("fps", idle_fps_cfg)
        idle_hold_f   = max(1, round(fps / idle_fps_f))
        # Idle en ping-pong normal, ou inversé si dernier segment reverse
        idle_base     = list(reversed(idle_frames_f)) if final_reverse else list(idle_frames_f)
        idle_pp_f     = idle_base + idle_base[-2:0:-1]
        ii, ic = 0, 0
        for ff in range(f, total_frames):
            if timeline[ff]["state"] == IDLE:
                timeline[ff] = {
                    "state":          IDLE,
                    "sprite":         idle_pp_f[ii % len(idle_pp_f)],
                    "x":              final_x,
                    "y":              final_y,
                    "flip_phase":     "idle_after",
                    "position":       final_pos,
                    "seg_flip_x":     final_flip_x,
                    "seg_gaze":       None,
                    "seg_gaze_inv_x": None,
                    "seg_gaze_inv_y": None,
                    "_positioned":    True,
                }
                ic += 1
                if ic >= idle_hold_f:
                    ic = 0
                    ii += 1

    return timeline


def fill_idle_positions(timeline, default_x, default_y, moves_cfg, fps):
    """
    Remplit x/y des frames idle initiales (non encore positionnees).
    Les frames marquees _positioned=True (ecrites par build_move_timeline)
    sont ignorees.
    """
    checkpoints = [(0, default_x, default_y)]
    for mv in sorted(moves_cfg, key=lambda m: m["at_second"]):
        # Recupere la position finale du move (dernier segment ou syntaxe legacy)
        if "segments" in mv:
            last = mv["segments"][-1]
            checkpoints.append((int(mv["at_second"] * fps),
                                last["to"]["x"], last["to"]["y"]))
        else:
            checkpoints.append((int(mv["at_second"] * fps),
                                mv["to_position"]["x"], mv["to_position"]["y"]))
    ti, cur_x, cur_y = 0, default_x, default_y
    for f, entry in enumerate(timeline):
        while ti + 1 < len(checkpoints) and f >= checkpoints[ti + 1][0]:
            ti   += 1
            cur_x = checkpoints[ti][1]
            cur_y = checkpoints[ti][2]
        if entry["state"] == IDLE and not entry.get("_positioned", False):
            entry["x"] = cur_x
            entry["y"] = cur_y


# ---------------------------------------------------------------------------
# Transform utilitaire
# ---------------------------------------------------------------------------

def transform_img(img, scale, flip_x, rotation=0.0):
    if scale != 1.0:
        w = max(1, round(img.width  * scale))
        h = max(1, round(img.height * scale))
        img = img.resize((w, h), Image.LANCZOS)
    if rotation:
        img = img.rotate(-rotation, resample=Image.BICUBIC, expand=True)
    if flip_x:
        img = img.transpose(Image.FLIP_LEFT_RIGHT)
    return img


@lru_cache(maxsize=SPRITE_CACHE_MAX)
def load_transformed(path_str, scale, flip_x, rotation=0.0):
    """
    Sprite RGBA charge puis transforme (scale/flip/rotation), mis en cache.

    ATTENTION : l'image retournee est PARTAGEE entre tous les appelants — ne
    jamais la modifier en place (paste dessus, putalpha, etc.). Faire un
    .copy() avant toute modification. Toujours appeler avec les 4 arguments
    en positionnel pour que les appels equivalents partagent la meme entree.
    """
    return transform_img(load_rgba(path_str), scale, flip_x, rotation)


# ---------------------------------------------------------------------------
# Resolution config overlay
# ---------------------------------------------------------------------------

def resolve_overlay_cfg(anim_cfg, base_filename, overlay_key):
    """
    Fusionne default[overlay_key] avec l'eventuelle surcharge dans frames_config.
    Supporte les sous-dicts "anchor" et "offset" (merge profond).
    """
    default_cfg = dict(anim_cfg.get("default", {}).get(overlay_key, {}))
    for sub in ("anchor", "offset"):
        if sub in default_cfg:
            default_cfg[sub] = dict(default_cfg[sub])

    for fc in anim_cfg.get("frames_config", []):
        if fc.get("frame") == base_filename and overlay_key in fc:
            override = fc[overlay_key]
            for sub in ("anchor", "offset"):
                if sub in override:
                    default_cfg.setdefault(sub, {})
                    default_cfg[sub] = {**default_cfg[sub], **override[sub]}
            for k, v in override.items():
                if k not in ("anchor", "offset"):
                    default_cfg[k] = v
            break

    return default_cfg


# ---------------------------------------------------------------------------
# Composite
# ---------------------------------------------------------------------------

_COMPOSITE_CACHE = OrderedDict()


def composite_character(
    character_id, position, char_settings,
    state, eye_emotion, mouth_emotion,
    base_file, eye_file, mouth_file,
    char_scale, overlay_scale, global_flip_x,
    gaze_offset=(0, 0),
    gaze_is_override=False,
    ep_gaze_invert_x=None,
    ep_gaze_invert_y=None,
):
    """
    Version avec cache (LRU borne a COMPOSITE_CACHE_MAX) de
    _composite_character_uncached().

    Le sprite compose ne depend que des arguments ci-dessous (char_settings
    est fixe pour un character_id donne) : on le reutilise donc tant que
    l'etat, le clignement, le vizeme, le regard et le flip ne changent pas.

    L'image retournee est PARTAGEE : l'appelant ne doit que la coller sur la
    frame, jamais la modifier.
    """
    key = (character_id, position, state, eye_emotion, mouth_emotion,
           base_file, eye_file, mouth_file,
           char_scale, overlay_scale, bool(global_flip_x),
           tuple(gaze_offset), bool(gaze_is_override),
           ep_gaze_invert_x, ep_gaze_invert_y)

    cached = _COMPOSITE_CACHE.get(key)
    if cached is not None:
        _COMPOSITE_CACHE.move_to_end(key)
        return cached

    img = _composite_character_uncached(
        character_id, position, char_settings,
        state, eye_emotion, mouth_emotion,
        base_file, eye_file, mouth_file,
        char_scale, overlay_scale, global_flip_x,
        gaze_offset, gaze_is_override,
        ep_gaze_invert_x, ep_gaze_invert_y,
    )
    _COMPOSITE_CACHE[key] = img
    if len(_COMPOSITE_CACHE) > COMPOSITE_CACHE_MAX:
        _COMPOSITE_CACHE.popitem(last=False)
    return img


def _composite_character_uncached(
    character_id, position, char_settings,
    state, eye_emotion, mouth_emotion,
    base_file, eye_file, mouth_file,
    char_scale, overlay_scale, global_flip_x,
    gaze_offset=(0, 0),
    gaze_is_override=False,
    ep_gaze_invert_x=None,
    ep_gaze_invert_y=None,
):
    """
    Assemble les calques dans cet ordre :
        base -> FULL -> PUPILS -> UPPER-EYELID -> LOWER-EYELID -> mouth

    Les calques actifs dependent de eye_file (etat du clignement) :
        OPEN.png      -> FULL + PUPILS
        HALF-OPEN.png -> FULL + PUPILS + UPPER-EYELID
        CLOSED.png    -> FULL + PUPILS + UPPER-EYELID + LOWER-EYELID

    Tous les calques oculaires (sauf PUPILS) partagent l'anchor et le scale
    de eye_layers dans character-settings.

    PUPILS est positionne via :
        pupils.anchor (relatif a eye_layers.anchor) + pupils.offset + gaze_offset
    L'offset x du gaze est inverse automatiquement quand base_flip est actif —
    sauf si gaze_is_override est True (cas normal desormais : gaze fourni par
    le segment actif de l'episode, ou par le gaze statique / gaze_timeline de
    l'episode en l'absence de segment) : dans ce cas le decalage est applique
    tel quel, en dernier, dans l'espace ecran final, prioritaire sur toute
    inversion (gaze_invert_x/y) et insensible au flip du personnage.
    """
    pos_cfg  = char_settings["positions"][str(position)]
    anim_key = STATE_TO_ANIM_KEY[state]
    anim_cfg = pos_cfg[anim_key]
    base_dir = STATE_TO_BASE_DIR[state]

    # --- Configs ---
    eye_layers_cfg = resolve_overlay_cfg(anim_cfg, base_file, "eye_layers")
    pupils_cfg     = resolve_overlay_cfg(anim_cfg, base_file, "pupils")
    mouth_cfg      = resolve_overlay_cfg(anim_cfg, base_file, "mouth")

    # gaze_invert_x : si la position definit explicitement "gaze_invert_x" dans
    # character-settings, cette valeur fait foi. Sinon, elle est deduite
    # automatiquement du flip_x statique de l'etat IDLE de cette position
    # (pas de l'etat d'animation courant : idle/transitions/moves peuvent avoir
    # des flip_x differents pour des raisons d'assets, ce qui ferait "flapper"
    # le regard pendant les transitions si on se basait sur l'etat courant).
    if "gaze_invert_x" in pos_cfg:
        gaze_invert_x = bool(pos_cfg["gaze_invert_x"])
    else:
        idle_eye_layers_cfg = pos_cfg.get("idle", {}).get("default", {}).get("eye_layers", {})
        gaze_invert_x = bool(idle_eye_layers_cfg.get("flip_x", False))

    gaze_invert_y = pos_cfg.get("gaze_invert_y", False)

    # Override depuis l'épisode si défini (priorité absolue sur character-settings)
    if ep_gaze_invert_x is not None:
        gaze_invert_x = bool(ep_gaze_invert_x)
    if ep_gaze_invert_y is not None:
        gaze_invert_y = bool(ep_gaze_invert_y)

    eye_anchor    = eye_layers_cfg.get("anchor", {})
    pupils_anchor = pupils_cfg.get("anchor", {})
    pupils_offset = pupils_cfg.get("offset", {})
    mouth_anchor  = mouth_cfg.get("anchor",  {})

    eye_scale    = float(eye_layers_cfg.get("scale",    1.0))
    pupils_scale = float(pupils_cfg.get("scale",        1.0))
    mouth_scale  = float(mouth_cfg.get("scale",         1.0))
    eye_rot      = float(eye_layers_cfg.get("rotation", 0.0))
    mouth_rot    = float(mouth_cfg.get("rotation",      0.0))

    base_flip    = global_flip_x ^ bool(anim_cfg.get("flip_x",          False))
    eye_flip     = global_flip_x ^ bool(eye_layers_cfg.get("flip_x",    False))
    mouth_flip   = global_flip_x ^ bool(mouth_cfg.get("flip_x",         False))

    # Par defaut, la pupille suit le meme flip que le blanc de l'oeil / paupieres
    # (eye_flip), pour rester coherente visuellement avec son "contenant".
    # Un "pupils.flip_x" explicite dans character-settings permet de la
    # decoupler si necessaire.
    if "flip_x" in pupils_cfg:
        pupils_flip = global_flip_x ^ bool(pupils_cfg.get("flip_x", False))
    else:
        pupils_flip = eye_flip

    # --- Base ---
    base_path = pos_dir(character_id, position) / base_dir / base_file
    if not _exists(str(base_path)):
        sys.exit(f"[ERREUR] Sprite introuvable : {base_path}")
    # .copy() obligatoire : les calques sont colles DANS cette image, alors
    # que l'original (cache) est partage.
    base   = load_transformed(str(base_path), char_scale, base_flip, 0.0).copy()
    base_w = base.width

    # --- Calques oculaires ---
    # Determine quels calques dessiner selon l'etat du clignement.
    # Fallback sur ["full", "pupils"] si eye_file inconnu.
    layers_to_draw = EYE_STATE_LAYERS.get(eye_file, ["full", "pupils"])

    # Precalcul de la position commune des calques non-pupils (en pixels vidéo)
    eye_anchor_x_raw = round(eye_anchor.get("x", 0) * char_scale)
    eye_anchor_y_raw = round(eye_anchor.get("y", 0) * char_scale)

    # Precalcul de la position pupils — ancré sur eye_anchor_x_raw déjà arrondi
    # pour éviter toute divergence d'arrondi entre FULL et PUPILS
    gaze_x, gaze_y = gaze_offset

    # gaze_px_delta / gaze_py_delta : decalage applique APRES le mirroring du
    # flip, donc dans l'espace ecran final. Reste a 0 hors override (le gaze
    # "normal" continue d'etre gere via effective_gaze_x/y, injecte avant le
    # mirroring, corrige par gaze_invert_x/y).
    gaze_px_delta = 0
    gaze_py_delta = 0

    if gaze_is_override:
        # Le segment actif definit explicitement son propre "gaze" : cette
        # valeur est absolue et prioritaire sur TOUTE propriete predefinie
        # pour l'orientation du regard (gaze_invert_x/y, deduits ou
        # explicites, character-settings ou episode). Elle est appliquee
        # telle quelle, dans l'espace ecran final, apres le mirroring lie au
        # flip du personnage — donc la meme valeur produit toujours la meme
        # direction visuelle, flip ou non.
        pupils_abs_x_raw = (eye_anchor_x_raw
                            + round(pupils_anchor.get("x", 0) * char_scale)
                            + round(pupils_offset.get("x",  0) * char_scale))
        pupils_abs_y_raw = (eye_anchor_y_raw
                            + round(pupils_anchor.get("y", 0) * char_scale)
                            + round(pupils_offset.get("y",  0) * char_scale))
        gaze_px_delta = round(gaze_x * char_scale)
        gaze_py_delta = round(gaze_y * char_scale)
    else:
        effective_gaze_x = (-gaze_x) if gaze_invert_x else gaze_x
        if ep_gaze_invert_y is not None:
            effective_gaze_y = (-gaze_y) if ep_gaze_invert_y else gaze_y
        else:
            effective_gaze_y = (-gaze_y) if gaze_invert_y else gaze_y

        pupils_abs_x_raw = (eye_anchor_x_raw
                            + round(pupils_anchor.get("x", 0) * char_scale)
                            + round(pupils_offset.get("x",  0) * char_scale)
                            + round(effective_gaze_x * char_scale))
        pupils_abs_y_raw = (eye_anchor_y_raw
                            + round(pupils_anchor.get("y", 0) * char_scale)
                            + round(pupils_offset.get("y",  0) * char_scale)
                            + round(effective_gaze_y * char_scale))

    for layer_key in layers_to_draw:
        layer_filename = EYE_LAYER_FILES[layer_key]
        lp = eye_layer_path(character_id, position, state, eye_emotion, layer_filename)

        if not _exists(str(lp)):
            print(f"  [WARN] Calque oculaire introuvable : {lp}")
            continue

        if layer_key == "pupils":
            layer_img = load_transformed(
                str(lp),
                char_scale * overlay_scale * pupils_scale,
                pupils_flip,
                eye_rot,
            )
            px = (base_w - pupils_abs_x_raw - layer_img.width) if base_flip else pupils_abs_x_raw
            px += gaze_px_delta
            py = pupils_abs_y_raw + gaze_py_delta
            base.paste(layer_img, (px, py), layer_img)

        else:
            layer_img = load_transformed(
                str(lp),
                char_scale * overlay_scale * eye_scale,
                eye_flip, eye_rot,
            )
            lx = (base_w - eye_anchor_x_raw - layer_img.width) if base_flip else eye_anchor_x_raw
            ly = eye_anchor_y_raw
            base.paste(layer_img, (lx, ly), layer_img)

    # --- Mouth ---
    mp = mouth_img_path(character_id, position, state, mouth_emotion, mouth_file)
    if _exists(str(mp)):
        mouth_img = load_transformed(str(mp),
                                     char_scale * overlay_scale * mouth_scale,
                                     mouth_flip, mouth_rot)
        mx_raw = round(mouth_anchor.get("x", 0) * char_scale)
        mx = (base_w - mx_raw - mouth_img.width) if base_flip else mx_raw
        my = round(mouth_anchor.get("y", 0) * char_scale)
        base.paste(mouth_img, (mx, my), mouth_img)
    else:
        print(f"  [WARN] Bouche introuvable : {mp}")

    return base


def composite_decor(decor_id, color, sprite_file, scale, flip_x, rotation=0.0):
    """
    Charge et transforme le sprite idle d'un décor.

    Contrairement a composite_character, il n'y a ici ni overlays (yeux /
    bouche), ni position, ni gaze : un décor est un unique sprite de base
    par frame idle, decline par couleur, transforme (scale/flip/rotation)
    et colle tel quel sur la frame.

    L'image retournee vient du cache de sprites (partagee) : ne pas la
    modifier en place.
    """
    path = decor_frame_path(decor_id, color, sprite_file)
    if not _exists(str(path)):
        sys.exit(f"[ERREUR] Sprite décor introuvable : {path}")
    return load_transformed(str(path), scale, flip_x, rotation)


def composite_static(static_id, idle_name, color, sprite_file, scale, flip_x):
    """
    Charge et transforme le sprite idle d'un personnage statique.

    Comme composite_decor : ni overlays (yeux/bouche), ni gaze. A la
    difference d'un décor, la position est geree par le caller
    (build_static_timeline) plutot que fixee une fois pour toutes, et
    plusieurs idles nommes coexistent (idle_name).

    L'image retournee vient du cache de sprites (partagee) : ne pas la
    modifier en place.
    """
    path = static_frame_path(static_id, idle_name, color, sprite_file)
    if not _exists(str(path)):
        sys.exit(f"[ERREUR] Sprite personnage statique introuvable : {path}")
    return load_transformed(str(path), scale, flip_x, 0.0)


# ---------------------------------------------------------------------------
# Rendu
# ---------------------------------------------------------------------------

def resolve_output_size(episode, preview=False):
    """
    Resolution de sortie de la video. En mode preview : moitie de la
    resolution (arrondie a un nombre pair, requis par yuv420p).
    """
    width, height = episode["output"]["resolution"]
    if preview:
        width  = max(2, (width  // 2) // 2 * 2)
        height = max(2, (height // 2) // 2 * 2)
    return width, height


def _decor_state_key(entry, f):
    """
    Cle hashable decrivant ce que dessine un décor a la frame f : None si
    inactif, sinon (fichier de frame idle, (scale, opacite, dx, dy), (x, y)).
    Sert de cle au cache "fond + décors de fond". La position (x, y) est
    incluse pour que deux frames ou un décor anime ("movement_timeline")
    occupe des positions differentes ne partagent jamais la meme entree de
    cache — sinon un décor en mouvement se figerait visuellement des que son
    sprite/effet redevient identique a une frame precedente.
    """
    f_start, f_end = entry["frame_start"], entry["frame_end"]
    if not (f_start <= f < f_end):
        return None
    sprite_file = None if entry["decor_type"] == "text" else entry["sprite_seq"][f]
    return (sprite_file, entry["effect_seq"][f - f_start], entry["pos_seq"][f])


def _paste_decor(frame, entry, f, world_w, world_h):
    """Colle le décor `entry` sur `frame` pour la frame f (rien si inactif)."""
    f_start, f_end = entry["frame_start"], entry["frame_end"]
    if not (f_start <= f < f_end):
        return  # hors de sa fenetre active ("active_window")

    decor_cfg = entry["cfg"]
    scale_mult, opacity, dx, dy = entry["effect_seq"][f - f_start]
    if opacity <= 0.0:
        return  # entierement transparent : rien a dessiner

    if entry["decor_type"] == "text":
        sprite_base = entry["static_sprite"]
    else:
        sprite_base = composite_decor(
            decor_id    = decor_cfg["decor"],
            color       = decor_cfg["color"],
            sprite_file = entry["sprite_seq"][f],
            scale       = float(decor_cfg.get("scale", 1.0)),
            flip_x      = bool(decor_cfg.get("flip_x", False)),
            rotation    = float(decor_cfg.get("rotation", 0.0)),
        )

    sprite, px, py = apply_decor_effects(
        sprite_base,
        *entry["pos_seq"][f],
        scale_mult, opacity, dx, dy,
    )
    if not _offscreen(px, py, sprite.width, sprite.height, world_w, world_h):
        frame.paste(sprite, (px, py), sprite)


def _paste_decor_fixed(frame, entry, f, px_scale):
    """
    Colle un décor "camera_fixed" sur `frame` (frame DE SORTIE, apres camera
    et overlays) pour la frame f. Les coordonnees / tailles du JSON sont
    exprimees dans la resolution de sortie d'origine ("output"."resolution",
    ex: 1920 de large) et multipliees par px_scale (largeur de sortie reelle /
    largeur d'origine, donc 0.5 en --preview), comme pour les overlays.
    """
    f_start, f_end = entry["frame_start"], entry["frame_end"]
    if not (f_start <= f < f_end):
        return  # hors de sa fenetre active ("active_window")

    decor_cfg = entry["cfg"]
    scale_mult, opacity, dx, dy = entry["effect_seq"][f - f_start]
    if opacity <= 0.0:
        return  # entierement transparent : rien a dessiner

    if entry["decor_type"] == "text":
        sprite_base = entry["static_sprite_px"]
    else:
        sprite_base = composite_decor(
            decor_id    = decor_cfg["decor"],
            color       = decor_cfg["color"],
            sprite_file = entry["sprite_seq"][f],
            scale       = float(decor_cfg.get("scale", 1.0)) * px_scale,
            flip_x      = bool(decor_cfg.get("flip_x", False)),
            rotation    = float(decor_cfg.get("rotation", 0.0)),
        )

    x, y = entry["pos_seq"][f]
    sprite, px, py = apply_decor_effects(
        sprite_base,
        x * px_scale, y * px_scale,
        scale_mult, opacity, dx * px_scale, dy * px_scale,
    )
    if not _offscreen(px, py, sprite.width, sprite.height, frame.width, frame.height):
        frame.paste(sprite, (px, py), sprite)


def render_frames(episode, frame_sink, visemes_data=None, preview=False):
    """
    Compose chaque frame de l'episode et la transmet a frame_sink(f, frame),
    ou `frame` est une image PIL RGB de la taille de sortie (cf.
    resolve_output_size()). L'appelant decide quoi en faire (pipe ffmpeg,
    PNG de debug...). `frame` peut etre ecrasee apres l'appel : copier si besoin.
    """
    fps           = episode["output"]["fps"]
    duration      = episode["output"]["duration_seconds"]
    total_frames  = fps * duration
    width, height = resolve_output_size(episode, preview)

    # Resolution "monde" du canvas de composition. Par defaut = resolution de
    # sortie *d'origine* (comportement identique a avant si aucune camera n'est
    # utilisee). La definir plus grande que la resolution de sortie donne de la
    # marge pour dezoomer (zoom < 1.0) sans montrer de bords vides. En mode
    # preview, le monde reste a la resolution complete : seules la sortie et
    # l'encodage sont reduits (positions des episodes inchangees).
    full_w, full_h   = episode["output"]["resolution"]
    world_w, world_h = episode["output"].get("world_resolution", [full_w, full_h])

    # Facteur resolution de sortie reelle / d'origine (0.5 en --preview) :
    # sert aux elements dessines apres la camera ("camera_fixed").
    px_scale = width / full_w if full_w else 1.0

    bg_path = EPISODES_IMAGES_DIR / episode["background"]["image"]
    if not bg_path.exists():
        sys.exit(f"[ERREUR] Background introuvable : {bg_path}")
    # RGB : le fond est opaque, inutile de trimballer un canal alpha.
    background = Image.open(bg_path).convert("RGB").resize((world_w, world_h))

    camera_cfg = episode.get("camera")
    camera_seq = build_camera_sequence(camera_cfg, total_frames, fps, world_w, world_h)
    if camera_cfg:
        print(f"  [INFO] Camera active "
              f"({'timeline' if camera_cfg.get('timeline') else 'statique'})")

    char_data = []
    for char_cfg in episode["characters"]:
        character_id  = char_cfg["character"]
        position      = char_cfg["position"]
        char_settings = load_character_settings(character_id)
        pos_cfg       = char_settings["positions"][str(position)]

        moves_cfg  = char_cfg.get("moves", [])
        default_x  = char_cfg["screen_position"]["x"]
        default_y  = char_cfg["screen_position"]["y"]
        char_scale = float(char_cfg.get("scale",         1.0))
        over_scale = float(char_cfg.get("overlay_scale", 1.0))
        flip_cfg   = char_cfg.get("flip_x", False)

        blink_cfg = pos_cfg["blink"]
        idle_vis  = pos_cfg["idle"]["default"]["mouth"].get("idle_viseme", "CLOSED.png")

        speaker         = char_cfg.get("speaker")
        viseme_timeline = None
        if speaker and visemes_data:
            viseme_timeline = visemes_data.get(speaker)
            if viseme_timeline is None:
                print(f"  [WARN] Speaker '{speaker}' introuvable dans le fichier visemes.")
            else:
                print(f"  [INFO] {character_id} -> speaker '{speaker}' "
                      f"({len(viseme_timeline)} visemes charges)")

        gaze_cfg      = char_cfg.get("gaze")
        gaze_timeline = char_cfg.get("gaze_timeline")
        gaze_seq      = build_gaze_sequence(gaze_cfg, gaze_timeline, total_frames, fps)
        if gaze_cfg or gaze_timeline:
            print(f"  [INFO] {character_id} -> gaze actif "
                  f"({'timeline' if gaze_timeline else 'statique'})")

        # Emotion timeline : bascule discrete de char_cfg["emotions"]["eyes"|"mouth"]
        # au cours de l'episode, cf. build_emotion_sequence().
        emotion_timeline = char_cfg.get("emotion_timeline")
        emotion_seq = build_emotion_sequence(
            char_cfg["emotions"]["eyes"],
            char_cfg["emotions"]["mouth"],
            emotion_timeline,
            total_frames, fps,
        )
        if emotion_timeline:
            print(f"  [INFO] {character_id} -> emotion_timeline actif "
                  f"({len(emotion_timeline)} keyframes)")

        # Inversion du regard depuis l'épisode — override total du character-settings
        ep_gaze_invert_x = char_cfg.get("gaze_invert_x", None)
        ep_gaze_invert_y = char_cfg.get("gaze_invert_y", None)

        timeline = build_move_timeline(moves_cfg, total_frames, fps, char_settings, position)
        fill_idle_positions(timeline, default_x, default_y, moves_cfg, fps)

        eye_seq   = build_eye_sequence(blink_cfg, total_frames, fps)
        mouth_seq = build_mouth_sequence(idle_vis, total_frames, fps, viseme_timeline)

        # Detecter les changements de position pour le log
        positions_used = sorted({tl["position"] for tl in timeline})
        if len(positions_used) > 1:
            print(f"  [INFO] {character_id} -> changement de position : {positions_used}")

        char_data.append({
            "kind":             "character",
            "layer":            float(char_cfg.get("layer", DEFAULT_CHARACTER_LAYER)),
            "cfg":              char_cfg,
            "settings":         char_settings,
            "timeline":         timeline,
            "eye_seq":          eye_seq,
            "mouth_seq":        mouth_seq,
            "gaze_seq":         gaze_seq,
            "emotion_seq":      emotion_seq,
            "char_scale":       char_scale,
            "overlay_scale":    over_scale,
            "flip_cfg":         flip_cfg,
            "ep_gaze_invert_x": ep_gaze_invert_x,
            "ep_gaze_invert_y": ep_gaze_invert_y,
        })

    # Décors : élément statique (pas de position, pas de moves), un seul
    # état idle, une variante par couleur (à la place de l'émotion).
    # "layer" optionnel (comme pour les personnages) : profondeur de
    # composition, cf. DEFAULT_CHARACTER_LAYER / DEFAULT_DECOR_LAYER.
    decor_data = []
    for decor_cfg in episode.get("decors", []):
        decor_type   = decor_cfg.get("type", "image")
        # "camera_fixed": true -> dessine APRES la camera (cf. en-tete du fichier)
        camera_fixed = bool(decor_cfg.get("camera_fixed", False))

        f_start, f_end = resolve_decor_window(decor_cfg, total_frames, fps)
        effect_seq = build_decor_effect_sequence(decor_cfg.get("effects"), f_start, f_end, fps)

        default_layer = DEFAULT_TEXT_DECOR_LAYER if decor_type == "text" else DEFAULT_DECOR_LAYER
        entry = {
            "kind":         "decor",
            "decor_type":   decor_type,
            "camera_fixed": camera_fixed,
            "layer":        float(decor_cfg.get("layer", default_layer)),
            "cfg":          decor_cfg,
            "frame_start":  f_start,
            "frame_end":    f_end,
            "effect_seq":   effect_seq,
        }

        # Position par frame : fixe (screen_position) ou animee via
        # "movement_timeline" (deplacement continu, interpole) — cf.
        # build_decor_position_sequence(). Commun aux décors image et texte.
        pos_seq = build_decor_position_sequence(
            decor_cfg["screen_position"], decor_cfg.get("movement_timeline"),
            total_frames, fps,
        )

        if decor_type == "text":
            entry["base_sprite"] = render_text_sprite(decor_cfg)

            # Sprite texte apres scale/flip/rotation "statiques" du décor
            # (hors effets) : constant sur toute la fenetre active, donc
            # calcule une seule fois ici et reutilise a chaque frame.
            static_sprite = transform_img(
                entry["base_sprite"],
                float(decor_cfg.get("scale", 1.0)),
                bool(decor_cfg.get("flip_x", False)),
                float(decor_cfg.get("rotation", 0.0)),
            )
            entry["static_sprite"] = static_sprite

            # "align": "center" (optionnel, décors texte uniquement) : centre
            # horizontalement sur la largeur de la video plutot que d'utiliser
            # "screen_position.x" (ou le x de "movement_timeline") tel quel —
            # la largeur du sprite texte (post scale/flip/rotation du décor,
            # hors effets) est constante, donc le centrage reste valable sur
            # toute la fenetre active. Seul le x est remplace : le y anime
            # par "movement_timeline" (le cas echeant) reste actif.
            # Un décor "camera_fixed" se centre sur la largeur de SORTIE, pas
            # sur celle du monde.
            if decor_cfg.get("align") == "center":
                center_w = full_w if camera_fixed else world_w
                resolved_x = (center_w - static_sprite.width) / 2
                pos_seq = [(resolved_x, y) for (_, y) in pos_seq]

            # Variante a l'echelle de la resolution de sortie reelle (preview)
            # pour les décors "camera_fixed".
            if camera_fixed:
                if px_scale == 1.0:
                    entry["static_sprite_px"] = static_sprite
                else:
                    entry["static_sprite_px"] = transform_img(
                        entry["base_sprite"],
                        float(decor_cfg.get("scale", 1.0)) * px_scale,
                        bool(decor_cfg.get("flip_x", False)),
                        float(decor_cfg.get("rotation", 0.0)),
                    )
        else:
            decor_id       = decor_cfg["decor"]
            decor_settings = load_decor_settings(decor_id)
            idle_cfg       = decor_settings["idle"]
            color          = decor_cfg["color"]

            if color not in idle_cfg.get("colors", {}):
                sys.exit(f"[ERREUR] Couleur '{color}' introuvable pour le décor '{decor_id}'.")

            frames    = idle_cfg["colors"][color]["frames"]
            fps_cfg   = idle_cfg.get("fps", 8)
            pause_cfg = idle_cfg.get("pause_seconds")
            # "loop_mode" dans decor-settings.json ("idle"."loop_mode") :
            # "ping_pong" (defaut) ou "loop", cf. build_decor_idle_sequence().
            loop_mode = idle_cfg.get("loop_mode", DECOR_LOOP_PING_PONG)
            entry["sprite_seq"] = build_decor_idle_sequence(
                frames, fps_cfg, total_frames, fps, pause_cfg, loop_mode
            )

        entry["pos_seq"] = pos_seq
        decor_data.append(entry)

    if decor_data:
        print(f"  [INFO] Décors : "
              f"{[d['cfg'].get('decor', d['cfg'].get('id', '?')) for d in decor_data]}")
        timed = [d for d in decor_data if d["frame_start"] > 0 or d["frame_end"] < total_frames]
        if timed:
            print(f"  [INFO] Décors temporises : "
                  f"{[(d['cfg'].get('id', '?'), d['frame_start']/fps, d['frame_end']/fps) for d in timed]}")

    # Décors "camera_fixed" : retires de la composition "monde" (donc non
    # affectes par la camera) et dessines apres la camera + les overlays.
    # Tri stable par layer DECROISSANT, comme pour render_order.
    fixed_decors = sorted([d for d in decor_data if d["camera_fixed"]],
                          key=lambda e: e["layer"], reverse=True)
    decor_data   = [d for d in decor_data if not d["camera_fixed"]]
    if fixed_decors:
        print(f"  [INFO] Décors fixes a l'ecran (hors camera) : "
              f"{[d['cfg'].get('id', '?') for d in fixed_decors]}")

    # Personnages statiques : comme un décor (pas de yeux/bouche, pas de
    # moves/transitions, boucle idle toujours simple/reguliere), mais avec
    # une position (comme un personnage) et plusieurs idles nommes possibles,
    # cf. build_static_timeline() / composite_static().
    static_data = []
    for static_cfg in episode.get("statics", []):
        static_id      = static_cfg["static"]
        static_settings = load_static_settings(static_id)
        idles_cfg      = static_settings.get("idles", {})
        color          = static_cfg["color"]

        # Les cycles d'idle demarrent au DEBUT de la fenetre d'apparition du static
        # (et non a t=0 de l'episode) : un static lance a 12 s joue son idle depuis
        # sa 1ere frame, quel que soit le static precedent.
        seq_start, _ = resolve_decor_window(static_cfg, total_frames, fps)
        timeline = build_static_timeline(static_cfg, total_frames, fps)

        # "active_window" (duree d'apparition / duree de vie du personnage
        # statique) : meme champ et meme semantique que pour les décors
        # (cf. resolve_decor_window()) — { "start_second": .., "duration_seconds": .. }.
        # Absent -> visible sur toute la duree de l'episode (comportement
        # historique, inchange).
        f_start, f_end = resolve_decor_window(static_cfg, total_frames, fps)

        # Une image idle par frame de la fenetre active, construite session par
        # session (session = segment limite a la fenetre).
        sprite_seq  = []
        shared_seqs = {}   # sessions sans pause_before/after : sequence commune
        s_start = f_start
        while s_start < f_end:
            tl = timeline[s_start]
            s_end = s_start + 1
            while s_end < f_end and timeline[s_end] is tl:
                s_end += 1

            idle_name = tl["idle"]
            if idle_name not in idles_cfg:
                sys.exit(f"[ERREUR] Idle '{idle_name}' introuvable pour le "
                         f"personnage statique '{static_id}'.")
            idle_cfg = idles_cfg[idle_name]
            if color not in idle_cfg.get("colors", {}):
                sys.exit(f"[ERREUR] Couleur '{color}' introuvable pour l'idle "
                         f"'{idle_name}' du personnage statique '{static_id}'.")
            frames = idle_cfg["colors"][color]["frames"]
            # "duration_seconds" (duree d'un cycle complet de l'idle, ex: 2.0)
            # est prioritaire sur "fps" quand les deux sont presents : fps_cfg
            # est alors deduit du nombre de frames pour que le cycle entier
            # dure exactement duration_seconds, quel que soit le nombre de
            # frames. Sans "duration_seconds", comportement inchange ("fps",
            # defaut 8).
            if "duration_seconds" in idle_cfg:
                loop_duration_s = float(idle_cfg["duration_seconds"])
                if loop_duration_s <= 0:
                    sys.exit(f"[ERREUR] duration_seconds doit etre > 0 pour "
                             f"l'idle '{idle_name}' du personnage statique "
                             f"'{static_id}'.")
                fps_cfg = len(frames) / loop_duration_s
            else:
                fps_cfg = idle_cfg.get("fps", 8)
            # "pause_seconds" ({"min":.., "max":..}) optionnel : pause sur la
            # 1ere frame de l'idle ENTRE deux series. loop_mode reste force a
            # "loop" (jamais de ping-pong, a la difference d'un décor).
            pause_cfg = idle_cfg.get("pause_seconds")

            # Episode (segment / static) prioritaire sur static-settings.json
            pauses = {}
            for key in ("pause_before", "pause_after"):
                value = tl[key] if tl[key] is not None else idle_cfg.get(key)
                if value is not None:
                    value = float(value)
                    if value < 0:
                        sys.exit(f"[ERREUR] {key} doit etre >= 0 pour l'idle "
                                 f"'{idle_name}' du personnage statique "
                                 f"'{static_id}'.")
                pauses[key] = value

            # Frame de la pause_after : index (negatif accepte) ou nom de fichier
            after_frame = tl["pause_after_frame"]
            if after_frame is None:
                after_frame = idle_cfg.get("pause_after_frame")
            if after_frame is not None:
                if isinstance(after_frame, str):
                    if after_frame not in frames:
                        sys.exit(f"[ERREUR] pause_after_frame '{after_frame}' absente "
                                 f"des frames de l'idle '{idle_name}' du personnage "
                                 f"statique '{static_id}'.")
                else:
                    try:
                        after_frame = frames[int(after_frame)]
                    except IndexError:
                        sys.exit(f"[ERREUR] pause_after_frame hors limites pour l'idle "
                                 f"'{idle_name}' du personnage statique '{static_id}' "
                                 f"({len(frames)} frames).")

            if all(v is None for v in pauses.values()):
                if idle_name not in shared_seqs:
                    shared_seqs[idle_name] = build_decor_idle_sequence(
                        frames, fps_cfg, max(0, total_frames - seq_start), fps,
                        pause_cfg=pause_cfg, loop_mode=DECOR_LOOP_LOOP,
                    )
                sprite_seq += shared_seqs[idle_name][s_start - seq_start:s_end - seq_start]
            else:
                sprite_seq += build_static_session_sequence(
                    frames, fps_cfg, s_end - s_start, fps,
                    pause_cfg=pause_cfg, after_frame=after_frame, **pauses)
            s_start = s_end

        # "effects" (scale / fade / slide) : meme champ et meme semantique que
        # pour les décors (cf. build_decor_effect_sequence()), relatifs au
        # DEBUT de la fenetre active du static. S'appliquent par-dessus la
        # pose courante (segments inclus). Absent -> aucun effet.
        effect_seq = build_decor_effect_sequence(static_cfg.get("effects"), f_start, f_end, fps)

        static_data.append({
            "kind":               "static",
            "layer":              float(static_cfg.get("layer", DEFAULT_STATIC_LAYER)),
            "cfg":                static_cfg,
            "static_id":          static_id,
            "color":              color,
            "timeline":           timeline,
            "sprite_seq":         sprite_seq,
            "frame_start":        f_start,
            "frame_end":          f_end,
            "effect_seq":         effect_seq,
        })

    if static_data:
        print(f"  [INFO] Personnages statiques : "
              f"{[d['static_id'] for d in static_data]}")

    # Overlays (voile grisé + particules), appliques apres la camera.
    overlay_data = build_overlays(episode.get("overlays"), total_frames, fps,
                                  width, height, full_w)
    if overlay_data:
        print(f"  [INFO] Overlays : "
              f"{[(o['cfg'].get('id', '?'), o['frame_start']/fps, o['frame_end']/fps) for o in overlay_data]}")

    # Ordre de composition : tri stable par layer DECROISSANT (arrière-plan ->
    # premier plan) — layer bas = devant, layer haut = derriere. A layer
    # egal, l'ordre d'apparition dans char_data/decor_data est conserve (les
    # personnages, ajoutes en premier, sont donc dessines — et retrouves
    # derriere — avant les decors de meme layer).
    render_order = sorted(char_data + static_data + decor_data, key=lambda e: e["layer"], reverse=True)
    if any(e["layer"] != DEFAULT_CHARACTER_LAYER for e in char_data) or \
       any(e["layer"] != DEFAULT_STATIC_LAYER for e in static_data) or \
       any(e["layer"] != DEFAULT_DECOR_LAYER for e in decor_data):
        print(f"  [INFO] Ordre de composition (layers) : "
              f"{[(e['kind'], e['cfg'].get('character', e['cfg'].get('static', e['cfg'].get('decor', e['cfg'].get('id')))), e['layer']) for e in render_order]}")

    # Décors "de fond" : la serie de décors situee tout au debut de
    # render_order (donc derriere tout personnage / statique). Ils se
    # collent directement sur le fond opaque, on peut donc mettre en cache
    # l'image "fond + ces décors" pour chaque combinaison d'etats distincte
    # (cf. _decor_state_key) au lieu de les recoller a chaque frame.
    n_lead = 0
    while n_lead < len(render_order) and render_order[n_lead]["kind"] == "decor":
        n_lead += 1
    lead_entries = render_order[:n_lead]
    rest_entries = render_order[n_lead:]
    lead_cache   = OrderedDict()

    for f in range(total_frames):
        lead_key   = tuple(_decor_state_key(e, f) for e in lead_entries)
        lead_frame = lead_cache.get(lead_key)
        if lead_frame is None:
            lead_frame = background.copy()
            for entry in lead_entries:
                _paste_decor(lead_frame, entry, f, world_w, world_h)
            lead_cache[lead_key] = lead_frame
            if len(lead_cache) > LEAD_CACHE_MAX:
                lead_cache.popitem(last=False)
        else:
            lead_cache.move_to_end(lead_key)
        frame = lead_frame.copy()

        for entry in rest_entries:
            if entry["kind"] == "static":
                if not (entry["frame_start"] <= f < entry["frame_end"]):
                    continue  # hors de sa fenetre d'apparition ("active_window")

                tl          = entry["timeline"][f]
                sprite_file = entry["sprite_seq"][f - entry["frame_start"]]

                scale_mult, opacity, dx, dy = entry["effect_seq"][f - entry["frame_start"]]
                if opacity <= 0.0:
                    continue  # entierement transparent : rien a dessiner

                sprite = composite_static(
                    static_id   = entry["static_id"],
                    idle_name   = tl["idle"],
                    color       = entry["color"],
                    sprite_file = sprite_file,
                    scale       = tl["scale"],
                    flip_x      = tl["flip_x"],
                )
                # Effets (zoom centre, fondu, glissement) — identiques aux décors.
                # Sans effet : (1,1,0,0) -> meme resultat qu'un paste direct.
                sprite, sx, sy = apply_decor_effects(
                    sprite, tl["x"], tl["y"], scale_mult, opacity, dx, dy)
                if not _offscreen(sx, sy, sprite.width, sprite.height, world_w, world_h):
                    frame.paste(sprite, (sx, sy), sprite)
                continue

            if entry["kind"] == "decor":
                _paste_decor(frame, entry, f, world_w, world_h)
                continue

            cd          = entry
            char_cfg    = cd["cfg"]
            tl          = cd["timeline"][f]
            flip_phase  = tl.get("flip_phase", "idle_before")
            seg_flip_x  = tl.get("seg_flip_x", None)

            # seg_flip_x defini sur le segment => override total du flip_cfg personnage
            # seg_flip_x absent (None) => comportement normal via flip_cfg + flip_phase
            if seg_flip_x is not None:
                global_flip = bool(seg_flip_x)
            else:
                global_flip = resolve_flip_x(cd["flip_cfg"], flip_phase)

            # La position est resolue depuis la timeline (peut avoir change)
            active_position = tl["position"]

            # Priorité : segment > épisode > character-settings
            frame_gaze_inv_x = tl.get("seg_gaze_inv_x", None)
            frame_gaze_inv_y = tl.get("seg_gaze_inv_y", None)
            if frame_gaze_inv_x is None:
                frame_gaze_inv_x = cd["ep_gaze_invert_x"]
            if frame_gaze_inv_y is None:
                frame_gaze_inv_y = cd["ep_gaze_invert_y"]

            # Gaze : si le segment actif definit son propre "gaze", il est
            # utilise tel quel. Sinon, on retombe sur le gaze global du
            # personnage (gaze_seq, statique ou gaze_timeline de l'episode),
            # egalement utilise tel quel — aucune des deux sources n'est
            # inversee automatiquement (gaze_invert_x/y, deduit ou explicite,
            # est ignore dans les deux cas). C'est a l'auteur de l'episode de
            # fournir des coordonnees deja dans le bon sens ecran.
            seg_gaze = tl.get("seg_gaze", None)
            if seg_gaze is not None:
                frame_gaze_offset = (int(seg_gaze.get("x", 0)), int(seg_gaze.get("y", 0)))
            else:
                frame_gaze_offset = cd["gaze_seq"][f]
            gaze_is_override = True

            sprite = composite_character(
                character_id     = char_cfg["character"],
                position         = active_position,
                char_settings    = cd["settings"],
                state            = tl["state"],
                eye_emotion      = cd["emotion_seq"][f]["eyes"],
                mouth_emotion    = cd["emotion_seq"][f]["mouth"],
                base_file        = tl["sprite"],
                eye_file         = cd["eye_seq"][f],
                mouth_file       = cd["mouth_seq"][f],
                char_scale       = cd["char_scale"],
                overlay_scale    = cd["overlay_scale"],
                global_flip_x    = global_flip,
                gaze_offset      = frame_gaze_offset,
                gaze_is_override = gaze_is_override,
                ep_gaze_invert_x = frame_gaze_inv_x,
                ep_gaze_invert_y = frame_gaze_inv_y,
            )

            if not _offscreen(tl["x"], tl["y"], sprite.width, sprite.height, world_w, world_h):
                frame.paste(sprite, (tl["x"], tl["y"]), sprite)

        # --- Camera (zoom / pan) : applique en dernier, sur la composition finale ---
        zoom, cx, cy = camera_seq[f]
        if zoom != 1.0 or cx != world_w / 2 or cy != world_h / 2 or (world_w, world_h) != (width, height):
            frame = apply_camera(frame, zoom, cx, cy, world_w, world_h, width, height)

        # --- Overlays (voile grisé + particules) : par-dessus tout, apres la camera ---
        for ov in overlay_data:
            frame = apply_overlay(frame, ov, f, fps)

        # --- Décors "camera_fixed" (logo, titre fixe...) : apres la camera ET
        # les overlays, donc au-dessus du voile. Pour les mettre SOUS le voile,
        # deplacer cette boucle avant celle des overlays. ---
        for entry in fixed_decors:
            _paste_decor_fixed(frame, entry, f, px_scale)

        frame_sink(f, frame)

        if f % fps == 0:
            print(f"  Frame {f + 1}/{total_frames}", end="\r")

    print(f"\n  {total_frames} frames generees.")


# ---------------------------------------------------------------------------
# FFmpeg (pipe)
# ---------------------------------------------------------------------------

def start_ffmpeg(output_path, fps, width, height, audio_path=None, preview=False):
    """
    Lance ffmpeg en lisant les frames brutes (rgb24) sur son stdin.

    Si audio_path est fourni, la piste audio est muxee avec la video
    (re-encodee en AAC, calee sur la plus courte des deux pistes).
    Si audio_path est None, la video est generee sans piste audio
    (episode muet).

    Retourne (process, fichier_stderr). stderr est redirige vers un fichier
    temporaire (et non un pipe) pour ne jamais bloquer ffmpeg si on ne le lit
    pas pendant le rendu.
    """
    preset = "ultrafast" if preview else "fast"
    crf    = "28" if preview else "18"

    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo",
        "-pix_fmt", "rgb24",
        "-video_size", f"{width}x{height}",
        "-framerate", str(fps),
        "-i", "-",
    ]

    if audio_path:
        cmd += ["-i", str(audio_path)]

    cmd += [
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-preset", preset,
        "-crf", crf,
    ]

    if audio_path:
        cmd += [
            "-map", "0:v:0",
            "-map", "1:a:0",
            "-c:a", "aac",
            "-b:a", "192k",
            "-shortest",
        ]

    cmd += [str(output_path)]

    audio_note = f" (audio: {audio_path.name})" if audio_path else " (muet)"
    print(f"\n[FFMPEG] Pipe -> {output_path}{audio_note}"
          f"{' [preview]' if preview else ''}")

    err = tempfile.TemporaryFile()
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE,
                                stdout=subprocess.DEVNULL, stderr=err)
    except FileNotFoundError:
        err.close()
        sys.exit("[ERREUR] ffmpeg introuvable (non installe ou absent du PATH).")
    return proc, err


def finish_ffmpeg(proc, err, output_path):
    """Ferme le pipe, attend la fin d'ffmpeg et signale une eventuelle erreur."""
    try:
        proc.stdin.close()
    except (BrokenPipeError, OSError):
        pass
    returncode = proc.wait()
    if returncode != 0:
        err.seek(0)
        print("[FFMPEG STDERR]", err.read().decode(errors="replace"))
        err.close()
        sys.exit("[ERREUR] ffmpeg a echoue.")
    err.close()
    print("[OK] Video generee :", output_path)


# ---------------------------------------------------------------------------
# Point d'entree
# ---------------------------------------------------------------------------

def load_visemes(visemes_path):
    if not visemes_path:
        return None
    data = load_json(visemes_path)
    print(f"  [INFO] Visemes charges : {visemes_path.name} ({list(data.keys())} speakers)")
    return data


def main():
    parser = argparse.ArgumentParser(description="Render an episode from a JSON settings file.")
    parser.add_argument("--settings",    required=True)
    parser.add_argument(
        "--visemes", default=None,
        help=(
            "Fichier de timeline de visemes. Surcharge le champ 'visemes' "
            "de l'episode s'il est present."
        ),
    )
    parser.add_argument(
        "--output", default=None,
        help=(
            "Chemin ou nom du fichier video de sortie. Surcharge "
            "episode['output']['filename']. Si un chemin relatif est fourni, "
            "il est resolu depuis le dossier de sortie par defaut "
            "(episodes/videos) ; si absolu, utilise tel quel."
        ),
    )
    parser.add_argument(
        "--mute", action="store_true",
        help=(
            "Force un rendu sans audio, meme si le champ 'audio' est defini "
            "dans l'episode."
        ),
    )
    parser.add_argument(
        "--preview", action="store_true",
        help=(
            "Rendu rapide pour iterer : demi-resolution, ffmpeg ultrafast "
            "(crf 28). Sans --output, le fichier prend le suffixe '-preview'."
        ),
    )
    parser.add_argument("--keep-frames", action="store_true")
    args = parser.parse_args()

    episode = load_episode_settings(args.settings)

    # --visemes en ligne de commande est prioritaire ; sinon on retombe sur
    # le champ optionnel episode["visemes"] (cf. resolve_visemes_path()).
    if args.visemes:
        visemes_path = resolve_visemes_path(args.visemes)
    else:
        visemes_path = resolve_visemes_path(episode.get("visemes"))
    visemes_data = load_visemes(visemes_path)

    if args.mute:
        audio_path = None
    else:
        audio_path = resolve_audio_path(episode.get("audio"))

    output_dir = DEFAULT_OUTPUT_DIR

    if args.output:
        out_arg = Path(args.output)
        if out_arg.is_absolute():
            output_path = out_arg
            output_dir  = output_path.parent
        else:
            output_path = output_dir / out_arg
    else:
        output_path = output_dir / episode["output"]["filename"]
        if args.preview:
            output_path = output_path.with_name(
                f"{output_path.stem}-preview{output_path.suffix}"
            )

    output_dir.mkdir(parents=True, exist_ok=True)

    fps          = episode["output"]["fps"]
    total_frames = fps * episode["output"]["duration_seconds"]
    width, height = resolve_output_size(episode, args.preview)

    speakers = [c.get("speaker", "-") for c in episode["characters"]]
    print(f"[render_episode] Episode   : {episode['episode_id']}")
    print(f"  Resolution  : {[width, height]}"
          f"{' (preview)' if args.preview else ''}")
    print(f"  FPS         : {fps}")
    print(f"  Duree       : {episode['output']['duration_seconds']}s")
    print(f"  Sortie      : {output_path}")
    print(f"  Personnages : {[c['character'] for c in episode['characters']]}")
    if episode.get("statics"):
        print(f"  Statiques   : "
              f"{[s.get('static', '?') for s in episode['statics']]}")
    if episode.get("overlays"):
        print(f"  Overlays    : "
              f"{[o.get('id', '?') for o in episode['overlays']]}")
    if episode.get("decors"):
        print(f"  Décors      : "
              f"{[d.get('decor', d.get('id', '?')) for d in episode['decors']]}")
    print(f"  Speakers    : {speakers}")
    if visemes_path:
        print(f"  Visemes     : {visemes_path}")
    print(f"  Audio       : {audio_path if audio_path else '(aucun - episode muet)'}")

    # --keep-frames : PNG de debug ecrits en plus du pipe (compression legere
    # pour ne pas ralentir le rendu).
    debug_dir = None
    if args.keep_frames:
        debug_dir = output_dir / "frames_debug"
        debug_dir.mkdir(parents=True, exist_ok=True)
    pad = len(str(total_frames))

    proc, err = start_ffmpeg(output_path, fps, width, height,
                             audio_path=audio_path, preview=args.preview)

    def frame_sink(f, frame):
        if frame.size != (width, height):
            frame = frame.resize((width, height), Image.LANCZOS)
        try:
            proc.stdin.write(frame.tobytes())
        except (BrokenPipeError, OSError):
            finish_ffmpeg(proc, err, output_path)  # affiche l'erreur ffmpeg et quitte
            sys.exit("[ERREUR] ffmpeg s'est arrete pendant l'ecriture des frames.")
        if debug_dir is not None:
            frame.save(debug_dir / f"frame_{str(f).zfill(pad)}.png", compress_level=1)

    print("\n[1/1] Rendu des frames + encodage (pipe ffmpeg)...")
    try:
        render_frames(episode, frame_sink, visemes_data, preview=args.preview)
    except KeyboardInterrupt:
        proc.kill()
        raise
    except BaseException:
        # Erreur de rendu (asset manquant -> sys.exit, etc.) : ne pas laisser
        # ffmpeg en attente ni produire une video tronquee.
        proc.kill()
        raise

    finish_ffmpeg(proc, err, output_path)

    if debug_dir is not None:
        print(f"[DEBUG] Frames conservees dans : {debug_dir}")


if __name__ == "__main__":
    main()
