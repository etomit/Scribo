"""Génère le jeu de test : une courte réunion RP à 4 voix, avec termes du lexique dits « à l'oral ».

    python tools\\make_testset.py [--sortie tests\\data\\testset] [--voix models\\piper]

Voix de synthèse locales Piper (fr_FR) — téléchargées une fois depuis Hugging Face :
    moi (piste micro)      : tom        -> Alex Mercier (60)
    agent 59 (application) : upmc/pierre -> Jordan Kessler
    agent 42 (application) : siwis       -> Camille Navarro
    agent 71 (application) : gilles      -> Hugo Brennan
La piste application reçoit un effet « radio » (bande passante 300-3 400 Hz, saturation,
souffle, clics de squelch) sur une partie des répliques, et un chevauchement de parole.

Produit :
    audio/micro.wav, audio/application.wav   les deux pistes (48 kHz)
    inscription/<matricule>.wav              ~20 s par agent (phrases différentes) pour l'inscription
    reference.json                           texte attendu (forme canonique), locuteur, horodatage
Le jeu de test est volontairement artificiel (TTS) : il valide la chaîne et le lexique.
Pour une mesure réaliste, enregistrez une vraie réunion test et annotez-la (voir README).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parent.parent
RATE = 48000

VOICES = {
    "60": ("fr_FR-tom-medium", None),
    "59": ("fr_FR-upmc-medium", 1),       # pierre
    "42": ("fr_FR-siwis-medium", None),
    "71": ("fr_FR-gilles-low", None),
}
HF_PATHS = {
    "fr_FR-tom-medium": "fr/fr_FR/tom/medium/fr_FR-tom-medium",
    "fr_FR-upmc-medium": "fr/fr_FR/upmc/medium/fr_FR-upmc-medium",
    "fr_FR-siwis-medium": "fr/fr_FR/siwis/medium/fr_FR-siwis-medium",
    "fr_FR-gilles-low": "fr/fr_FR/gilles/low/fr_FR-gilles-low",
}

# (matricule, texte dit à l'oral [TTS], texte attendu [référence canonique], effet radio ?)
SCRIPT = [
    ("60", "Bonjour à tous, on commence la réunion de service. Ici Mercier, je prends les notes.",
           "Bonjour à tous, on commence la réunion de service. Ici Mercier, je prends les notes.", False),
    ("42", "Merci Alex. Premier point : hier soir le èl èsse pi di a eu un dix-treize à Vespucci.",
           "Merci Alex. Premier point : hier soir le LSPD a eu un 10-13 à Vespucci.", False),
    ("59", "Ici Kessler. J'étais sur place, on a demandé un dix trente-deux et les EMS sont arrivés en cinq minutes.",
           "Ici Kessler. J'étais sur place, on a demandé un 10-32 et les EMS sont arrivés en cinq minutes.", True),
    ("42", "Le blessé a été transporté au èl èsse èm cé. Le suspect est en garde à vue.",
           "Le blessé a été transporté au LSMC. Le suspect est en GAV.", False),
    ("71", "Brennan pour la HSP. On a eu trois dix-quatre-vingts cette semaine sur l'autoroute de Sandy Shores.",
           "Brennan pour la HSP. On a eu trois 10-80 cette semaine sur l'autoroute de Sandy Shores.", True),
    ("60", "D'accord. Camille, est-ce qu'on remonte le DEFCON ?",
           "D'accord. Camille, est-ce qu'on remonte le DEFCON ?", False),
    ("42", "Non, on reste en DEFCON cinq. Décision : on renforce les patrouilles à Vespucci le soir, deux unités minimum.",
           "Non, on reste en DEFCON 5. Décision : on renforce les patrouilles à Vespucci le soir, deux unités minimum.", False),
    ("59", "Dix-quatre. Je peux prendre le dispatch vendredi soir.",
           "10-4. Je peux prendre le dispatch vendredi soir.", True),
    ("42", "Parfait. Kessler, tu prépares aussi le rapport sur la fusillade pour jeudi.",
           "Parfait. Kessler, tu prépares aussi le rapport sur la fusillade pour jeudi.", False),
    ("59", "Reçu, le rapport sera prêt jeudi.",
           "Reçu, le rapport sera prêt jeudi.", True),
    ("71", "Autre chose : le radar de Paleto Bay est en panne, on ne peut plus faire de signal onze.",
           "Autre chose : le radar de Paleto Bay est en panne, on ne peut plus faire de Signal 11.", True),
    ("60", "Je note. Hugo, tu contactes le garage pour la réparation ?",
           "Je note. Hugo, tu contactes le garage pour la réparation ?", False),
    ("71", "Oui, je m'en occupe avant la fin de semaine.",
           "Oui, je m'en occupe avant la fin de semaine.", True),
    ("42", "Dernier point, la formation PPA de samedi est maintenue au CIR, avec deux cadets.",
           "Dernier point, la formation PPA de samedi est maintenue au CIR, avec deux cadets.", False),
    ("59", "Pour info, le èl èsse èsse dé nous a demandé du renfort à Bolingbroke la semaine prochaine.",
           "Pour info, le LSSD nous a demandé du renfort à Bolingbroke la semaine prochaine.", True),
    ("42", "On en reparlera à la prochaine réunion, ce n'est pas encore validé.",
           "On en reparlera à la prochaine réunion, ce n'est pas encore validé.", False),
    ("60", "Très bien. Si c'est tout, fin de réunion. Je passe dix-sept dans dix minutes.",
           "Très bien. Si c'est tout, fin de réunion. Je passe 10-7 dans dix minutes.", False),
    ("71", "Dix-quatre, bonne soirée à tous.",
           "10-4, bonne soirée à tous.", True),
]

# Phrases d'inscription (différentes de la réunion)
ENROLL = {
    "59": ["Bonjour, je suis l'officier Jordan Kessler, matricule cinquante-neuf.",
           "Je patrouille surtout dans le secteur sud, entre Davis et Strawberry.",
           "Quand je prends le dispatch, j'essaie de garder la radio claire et courte.",
           "J'aime bien les longues patrouilles de nuit, c'est plus calme qu'en journée.",
           "Pour moi, la priorité c'est la sécurité des collègues et des civils."],
    "42": ["Lieutenant Camille Navarro, matricule quarante-deux, bonjour.",
           "Je suis responsable des réunions de service et du suivi des formations.",
           "Les cadets doivent toujours patrouiller avec un supérieur, c'est la règle.",
           "Je relis les rapports chaque semaine et je valide les habilitations.",
           "N'hésitez pas à me contacter sur la radio si vous avez une question."],
    "71": ["Hugo Brennan, officier deux, je suis à la High Speed Patrol.",
           "Je passe la plupart de mon temps sur les autoroutes du comté.",
           "Les poursuites à grande vitesse demandent beaucoup de sang-froid.",
           "On utilise des véhicules rapides et des motos pour intercepter.",
           "Je fais aussi des contrôles radar quand le matériel fonctionne."],
}


def voice_path(voices_dir: Path, name: str) -> Path:
    p = voices_dir / f"{name}.onnx"
    if not p.exists():
        from huggingface_hub import hf_hub_download

        voices_dir.mkdir(parents=True, exist_ok=True)
        for ext in (".onnx", ".onnx.json"):
            src = hf_hub_download("rhasspy/piper-voices", HF_PATHS[name] + ext)
            (voices_dir / f"{name}{ext}").write_bytes(Path(src).read_bytes())
    return p


class Synth:
    def __init__(self, voices_dir: Path):
        from piper import PiperVoice

        self.voices = {}
        for mat, (name, _spk) in VOICES.items():
            if name not in self.voices:
                self.voices[name] = PiperVoice.load(str(voice_path(voices_dir, name)))

    def say(self, mat: str, text: str) -> np.ndarray:
        from piper.config import SynthesisConfig

        name, spk = VOICES[mat]
        voice = self.voices[name]
        cfg = SynthesisConfig(speaker_id=spk, length_scale=1.0)
        chunks = list(voice.synthesize(text, syn_config=cfg))
        sr = chunks[0].sample_rate
        audio = np.concatenate([c.audio_float_array for c in chunks]).astype(np.float32)
        return resample(audio, sr, RATE)


def resample(x: np.ndarray, sr: int, target: int) -> np.ndarray:
    if sr == target:
        return x
    import soxr

    return soxr.resample(x, sr, target).astype(np.float32)


def radio_effect(x: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    from scipy.signal import butter, sosfilt

    sos = butter(4, [300, 3400], btype="bandpass", fs=RATE, output="sos")
    y = sosfilt(sos, x)
    y = np.tanh(3.0 * y) / np.tanh(3.0)
    y += rng.normal(0, 0.012, len(y))                     # souffle
    click = rng.normal(0, 0.15, int(0.06 * RATE)) * np.hanning(int(0.06 * RATE))
    y = np.concatenate([click, y, click * 0.7])            # squelch
    return (0.8 * y / (np.max(np.abs(y)) + 1e-9)).astype(np.float32)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sortie", default=str(ROOT / "tests" / "data" / "testset"))
    ap.add_argument("--voix", default=str(ROOT / "models" / "piper"))
    ap.add_argument("--graine", type=int, default=7)
    args = ap.parse_args()
    out = Path(args.sortie)
    (out / "audio").mkdir(parents=True, exist_ok=True)
    (out / "inscription").mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(args.graine)
    synth = Synth(Path(args.voix))

    labels = {"60": "Alex Mercier (60)", "59": "Jordan Kessler (59)", "42": "Camille Navarro (42)",
              "71": "Hugo Brennan (71)"}
    clips = []
    for i, (mat, oral, ref, radio) in enumerate(SCRIPT):
        a = synth.say(mat, oral)
        if radio:
            a = radio_effect(a, rng)
        else:
            a = 0.7 * a / (np.max(np.abs(a)) + 1e-9)
        clips.append((mat, oral, ref, radio, a))

    # placement sur la ligne de temps : 1 s d'intro, pauses 0,5-1,1 s, un chevauchement de 0,6 s
    t = 1.0
    timeline = []
    for i, (mat, oral, ref, radio, a) in enumerate(clips):
        dur = len(a) / RATE
        if i == 9:          # « Reçu, le rapport… » chevauche la fin de la réplique précédente
            t -= 0.6
        timeline.append({"i": i, "matricule": mat, "locuteur": labels[mat], "piste": "micro" if mat == "60" else "application",
                         "debut": round(t, 3), "fin": round(t + dur, 3), "oral": oral, "reference": ref, "radio": radio})
        t += dur + float(rng.uniform(0.5, 1.1))
    total = t + 1.0
    mic = np.zeros(int(total * RATE), np.float32)
    app = np.zeros(int(total * RATE), np.float32)
    for seg, (_, _, _, _, a) in zip(timeline, clips):
        s = int(seg["debut"] * RATE)
        buf = mic if seg["piste"] == "micro" else app
        buf[s:s + len(a)] += a[: len(buf) - s]
    mic += rng.normal(0, 0.002, len(mic)).astype(np.float32)   # bruit de fond micro
    sf.write(out / "audio" / "micro.wav", np.clip(mic, -1, 1), RATE, subtype="PCM_16")
    sf.write(out / "audio" / "application.wav", np.stack([app, app], axis=1).clip(-1, 1), RATE, subtype="PCM_16")

    for mat, sentences in ENROLL.items():
        parts = []
        for k, sent in enumerate(sentences):
            a = synth.say(mat, sent)
            if k % 2 == 1:
                a = radio_effect(a, rng)  # inscription « via le jeu » : moitié radio, moitié proximité
            parts += [0.7 * a / (np.max(np.abs(a)) + 1e-9), np.zeros(int(0.4 * RATE), np.float32)]
        sf.write(out / "inscription" / f"{mat}.wav", np.concatenate(parts), RATE, subtype="PCM_16")

    ref = {"duree_s": round(total, 2), "locuteurs": labels, "segments": timeline,
           "attendus": {
               "decisions": ["rester en DEFCON 5", "renforcer les patrouilles à Vespucci le soir, deux unités minimum",
                             "formation PPA de samedi maintenue au CIR"],
               "taches": [{"qui": "Jordan Kessler", "quoi": "rapport sur la fusillade", "echeance": "jeudi"},
                          {"qui": "Jordan Kessler", "quoi": "prendre le dispatch", "echeance": "vendredi soir"},
                          {"qui": "Hugo Brennan", "quoi": "contacter le garage pour réparer le radar de Paleto Bay", "echeance": "fin de semaine"}],
               "points_a_suivre": ["renfort demandé par le LSSD à Bolingbroke (non validé)"],
               "termes": ["LSPD", "10-13", "Vespucci", "10-32", "EMS", "LSMC", "GAV", "HSP", "10-80", "Sandy Shores",
                          "DEFCON", "10-4", "dispatch", "Paleto Bay", "Signal 11", "PPA", "CIR", "LSSD", "Bolingbroke", "10-7"],
           }}
    (out / "reference.json").write_text(json.dumps(ref, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Jeu de test écrit dans {out} ({total:.1f} s, {len(timeline)} répliques)")


if __name__ == "__main__":
    main()
