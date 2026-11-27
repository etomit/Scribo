# Scribo

Enregistre vos réunions RP (GTA RP : LSPD, LSSD, EMS…), les transcrit et rédige le récap des avis.
Tout tourne sur votre PC : aucun son ni texte n'est envoyé sur Internet (seuls les modèles sont téléchargés).

> ⚠️ Prévenez toujours les participants qu'ils sont enregistrés et respectez le règlement du serveur.
> L'interface demande de le confirmer avant chaque enregistrement.

## Sommaire
1. [Fonctionnement](#1-fonctionnement)
2. [Installation](#2-installation)
3. [Utilisation](#3-utilisation)
4. [Lexique, agents, documents](#4-lexique-agents-documents)
5. [Choix techniques](#5-choix-techniques)
6. [Tests et bancs d'essai](#6-tests-et-bancs-dessai)
7. [Impact sur le jeu](#7-impact-sur-le-jeu)
8. [Dépannage](#8-dépannage)
9. [Structure du projet](#9-structure-du-projet)

## 1. Fonctionnement

Pendant la réunion, Scribo enregistre deux pistes : votre micro, et le son d'un seul processus (FiveM par
défaut). Rien n'est transcrit à ce moment-là, le GPU reste au jeu. À l'arrêt :

| Étape | Outil |
|---|---|
| Transcription | Whisper large-v3, beam 5, horodatage au mot |
| Intervenants | Piste micro = vous ; diarisation (pyannote ou repli) + empreintes vocales + indices (« ici 59 ») |
| Vocabulaire | Lexique (« lspidi » → LSPD, « dix-treize » → 10-13), puis relecture par le LLM avec les documents (RAG) |
| Récap | LLM local (Ollama, gemma4:12b) : « **Avis 59** (favorable) : … » + autres points |

Le récap rapporte des avis (favorable, défavorable, réservé, non tranché), jamais une montée actée. Boutons
« Copier pour Discord » (découpé en messages de 2000 caractères) et « Copier pour Google Docs ».
Compte rendu détaillé en option : `llm.compte_rendu_detaille: true`.

Transcrire en direct reste possible (`asr.live.activer: true`), mais en jeu (26/11/2026) le direct avait
jusqu'à 24 s de retard et des fragments faux, alors que la passe finale sur le même audio était correcte.

Fichiers dans `reunions/AAAA-MM-JJ_HHMM/` :
- `recap.md`, `compte_rendu.md` / `.json`, `transcription.md` / `.json` ;
- `audio/micro.flac`, `audio/application.flac` (pistes brutes, retraitement possible) et `audio/reunion.mp3`
  (les deux pistes mélangées, pour l'écoute) ;
- `perf.csv`, `meta.json`, `locuteurs.json`, `corrections_llm.json`.

## 2. Installation

### Configuration requise
| | Minimum | Recommandé |
|---|---|---|
| Système | Windows 10 (2004) ou 11, 64 bits | Windows 11 |
| Carte graphique | NVIDIA, pilote récent (CUDA ≥ 12.6) | NVIDIA RTX série 30/40/50 |
| Mémoire de la carte graphique NVIDIA (VRAM) | 8 Go | 12 Go (16 Go idéal pour garder le jeu ouvert) |
| Mémoire vive (RAM) | 16 Go | 32 Go |
| Cœurs du processeur | 6 cœurs | 8 cœurs |
| Espace disque libre | 35 Go | 50 Go sur SSD |

Mesuré sur RTX 4080 SUPER 16 Go, Ryzen 7 7800X3D, 64 Go : une réunion d'1 h est traitée en 4 à 5 min.
Sous le recommandé, le traitement est plus long ; sous le minimum, il peut être très lent ou planter.
L'installateur et l'application vérifient le PC (`python -m rpma.sysreq`).

### Installateur
Téléchargez `Scribo-Setup-vX.Y.Z.exe` depuis la [dernière version](https://github.com/etomit/Scribo/releases/latest)
et lancez-le (installateur non signé : « Informations complémentaires » → « Exécuter quand même »). Pas de droits
administrateur. Il vérifie le PC, copie Scribo dans `C:\Scribo`, puis lance `install.ps1` (20 à 60 min).
Relancé après un échec, il reprend où il s'était arrêté. Vos réunions, voix, agents, lexique et réglages ne sont
jamais écrasés.

Désinstallation : Paramètres > Applications > Scribo (il demande s'il faut garder vos données). Ollama se
désinstalle à part.

### Mises à jour automatiques
Au lancement, si Internet répond, Scribo compare sa version à la dernière publiée sur `etomit/Scribo`. Si elle
est plus récente, il la télécharge, l'installe et redémarre. En cours d'utilisation, un bandeau propose la mise
à jour (jamais pendant une réunion).
- Jamais touchés : réunions, voix, documents, modèles, Python.
- `config.yaml`, `knowledge/agents.yaml`, `knowledge/lexique.yaml` : remplacés seulement si vous ne les avez pas
  modifiés ; sinon la nouvelle version est déposée à côté (`….nouvelle-version`).
- Désactivable : `mises_a_jour.actives: false`. Un dépôt git n'est jamais mis à jour automatiquement.

### Publier une version (développeur)
```powershell
.\.venv\Scripts\python.exe tools\publier_version.py 1.2.0 "Ce qui change, en une phrase"
```
Vérifie que tout est commité, étiquette `v1.2.0`, fabrique le zip (sans `CLAUDE.md`, `docs/`, `tests/`,
`installer/`, `knowledge/docs/`) et l'installateur, puis crée la release publique. Nécessite `gh` et Inno Setup
6.7+ (`winget install JRSoftware.InnoSetup`). Vos fichiers personnels non commités ne sont jamais publiés.

### Installation manuelle
1. Clonez le dépôt.
2. Facultatif, pour la diarisation pyannote : créez un jeton *Read* sur https://huggingface.co/settings/tokens
   et acceptez les conditions de
   [speaker-diarization-community-1](https://huggingface.co/pyannote/speaker-diarization-community-1) et
   [wespeaker-voxceleb-resnet34-LM](https://huggingface.co/pyannote/wespeaker-voxceleb-resnet34-LM).
3. Dans le dossier :
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\install.ps1
   ```
   Le script (journal : `install.log`) vérifie Windows et le pilote NVIDIA, installe uv, ffmpeg, Ollama et
   Visual C++ via winget, crée `.venv` (Python 3.12), installe PyTorch CUDA puis les dépendances
   (`requirements.lock.txt`), demande le jeton Hugging Face (rangé dans le Gestionnaire d'identifiants
   Windows), télécharge les modèles et un LLM, lance le diagnostic et crée les raccourcis.

Options : `-Token aucun`, `-ModeleLLM qwen3:14b`, `-SansModeles`, `-SansOllama`, `-Recompiler` (proccap.exe),
`-Bancs` (modèles des bancs d'essai). Diagnostic : `.\.venv\Scripts\python.exe -m rpma diagnostic --whisper`.

## 3. Utilisation

Raccourci « Scribo » (ou `.\start.ps1`). L'interface s'ouvre dans sa propre fenêtre (Edge WebView2) ; la fermer
quitte Scribo. Serveur local sur http://127.0.0.1:7860. Navigateur à la place : `.\start.ps1 -Navigateur`.

### Pendant la réunion
1. **Sources** : le micro et l'application (FiveM, Discord…). Seule l'arborescence de ce processus est captée :
   pas le navigateur ni la musique. Si FiveM redémarre, la capture se reconnecte.
2. Cochez « J'ai prévenu les participants », puis **Démarrer**. Les VU-mètres montrent que le son arrive.
3. **Arrêter** lance la transcription et le récap (4 à 5 min pour 1 h) ; le résultat est dans « Réunions passées ».

| Raccourci (même en jeu) | Action |
|---|---|
| `Ctrl+Alt+N` | Démarrer / arrêter (bip aigu / grave) |
| `Ctrl+Alt+P` | Pause / reprise |

Raccourcis Windows standard (`RegisterHotKey`, sans crochet clavier), modifiables dans `config.yaml`.

### Après la réunion
- Lecteur MP3 ; cliquer une ligne de transcription la fait écouter.
- **Intervenants** : ▶ pour écouter une voix, puis choisir l'agent. La transcription et le récap sont mis à
  jour, et l'empreinte vocale de l'agent s'améliore.
- **Régénérer le récap** (LLM seul, ~1 min) ou **Retraiter tout**.
- En ligne de commande : `python -m rpma traiter reunions\2026-11-25_2100`, `python -m rpma regenerer …`.

## 4. Lexique, agents, documents

### `knowledge/lexique.yaml`
```yaml
termes:
  - canonique: LSPD
    variantes: ["lspidi"]                        # ce que Whisper risque d'écrire
    definition: Los Santos Police Department     # glossaire + relecture LLM
    categorie: service                           # service|unite|grade|lieu|poste|canal|procedure|terme
    priorite: 10                                 # 10 = en priorité dans le prompt de Whisper
codes_radio:
  - {code: "10-13", signification: Coups de feu tirés}
```
- Sigles épelés (« elle esse pé dé », « L.S.P.D. ») et codes radio en lettres (« dix-treize », « code quatre »)
  sont reconnus sans les lister.
- 10-7 / 10-8 / 10-9 ne sont convertis qu'en contexte radio (« je passe 17 » → « je passe 10-7 ») ;
  « 18 heures » reste intact.
- Whisper écrit « Sergent263 » pour « Sergent 2, 63 » : corrigé en « Sergent II, 63 ».
- Noms propres corrigés par similarité (rapidfuzz + phonétique) ; un mot français courant n'est jamais remplacé.
- Onglet **Lexique** : édition et bouton « Tester » (remplacements et prompt Whisper).

### Agents (onglet « Agents & voix » ou `knowledge/agents.yaml`)
```yaml
agents:
  - matricule: "59"
    nom: Jordan Kessler
    grade: Officier III
    surnoms: [Jordan, Kessler]
  - matricule: "60"
    nom: Alex Mercier
    moi: true          # la piste micro porte ce nom
```

### Voix
Onglet **Agents & voix** → agent → **Enregistrer la voix** (10 à 30 s de l'agent seul). Source « Application »
de préférence (sa voix telle qu'elle arrive en jeu), sinon micro ou fichier. Seule l'empreinte est gardée
(`knowledge/voix/<matricule>_speechbrain.npy`, 192 nombres), pas l'audio. Réglages : `locuteurs.seuil_similarite`
(0,45) et `seuil_fort` (0,62).

### Documents (`knowledge/docs/`)
PDF, DOCX, MD, TXT, indexés localement (bge-m3 + LanceDB) pour la relecture LLM. Réindexation automatique,
reportée après la réunion. Import de Google Docs : `python tools\import_gdocs.py`.

## 5. Choix techniques

| Choix | Pourquoi |
|---|---|
| `proccap.exe` (C++) pour la capture par processus | Aucune bibliothèque Python ne gère `PROCESS_LOOPBACK` de façon fiable. ~200 lignes sans dépendance, PCM horodaté sur stdout. |
| Horloge QPC commune | Les deux pistes sont alignées ; les silences du jeu sont comblés. |
| Enregistrement seul, Whisper large-v3 à l'arrêt | Mesuré : meilleure qualité, aucune charge GPU pendant le jeu. |
| Correction en 2 étages | Lexique déterministe d'abord, LLM ensuite, sans droit de réécrire une phrase ni d'inventer un chiffre (`rpma/llm/corrector.py`). |
| pyannote + ECAPA | Diarisation puis association groupes ↔ agents (algorithme hongrois). Sans jeton HF : regroupement hiérarchique. |
| VRAM séquentielle | Whisper → pyannote → bge-m3 → LLM, chacun déchargé avant le suivant. |
| LLM local (Ollama) | Choisi sur mesures (`tools\bench_llm.py`). Sortie limitée à 4096 jetons. |
| FastAPI + HTML | Léger, aucune dépendance JavaScript externe. |

Aucune télémétrie (coupée dans `rpma/env.py`), hors ligne au lancement, interface sur 127.0.0.1 uniquement.

## 6. Tests et bancs d'essai

```powershell
.\.venv\Scripts\python.exe -m pytest -q                          # tests unitaires
.\.venv\Scripts\python.exe tools\make_testset.py                 # génère le jeu de test (voix Piper)
.\.venv\Scripts\python.exe tools\eval_testset.py                 # WER avant/après lexique, intervenants
.\.venv\Scripts\python.exe tools\bench_asr.py                    # modèles et précisions Whisper
.\.venv\Scripts\python.exe tools\bench_llm.py --pull --heure     # LLM : qualité × temps sur 1 h simulée
.\.venv\Scripts\python.exe tools\test_isolation.py               # seul le processus choisi est capté
```
Le jeu de test (~100 s, 4 voix dont une avec effet radio) valide la chaîne ; pour une vraie mesure, comparez une
vraie réunion à une transcription manuelle. Résultats : `docs/BENCHMARKS.md`.

## 7. Impact sur le jeu

Chaque réunion écrit `perf.csv` (CPU, RAM, GPU, VRAM, CPU du jeu toutes les 2 s) et un résumé dans
`meta.json → performance`. Pendant la réunion, aucun modèle n'est chargé : capture et écriture FLAC seulement,
en priorité basse. Avec le direct, mesuré en jeu : GPU à 71 % en moyenne, latence p90 de 15 s.

## 8. Dépannage

| Problème | Solution |
|---|---|
| Rien n'est capté du jeu | Cliquez ↻ dans Sources ; testez `python -m rpma capture-test --cible fivem` (le jeu doit faire du son). Désactivez le mode exclusif de la sortie audio. |
| Micro muet | Paramètres Windows → Confidentialité → Microphone → autoriser les applications de bureau. |
| `cublas64_*.dll` / `cudnn*.dll` introuvable | `python -m rpma diagnostic --whisper`, relancez `install.ps1`, mettez à jour le pilote NVIDIA. |
| `torch.cuda.is_available() == False` | `uv pip uninstall torch torchaudio` puis `install.ps1`. |
| pyannote : 401/403 | Acceptez les conditions des deux modèles avec le compte du jeton, puis `python -m rpma token`. |
| « Intervenant N » au lieu d'un agent | Inscrivez la voix via « Application », plus longue ; ou choisissez l'agent après coup. |
| Un terme reste mal écrit | Onglet Lexique → « Tester », puis ajoutez la forme fautive dans `variantes`. |
| Récap vide | `ollama serve`, `ollama list`, puis « Régénérer ». Modèle absent : `ollama pull <modèle>` puis `python -m rpma choisir-llm <modèle>`. |
| Raccourci sans effet | Déjà pris par un autre logiciel : changez-le dans `config.yaml`. |
| Port 7860 occupé | `interface.port` dans `config.yaml`. |
| Fenêtre blanche | WebView2 manquant : `.\start.ps1 -Navigateur`. |

Journaux : `data/rpma.log`, `install.log`, et les fichiers de chaque réunion.

## 9. Structure du projet

```
config.yaml              configuration (commentée)
install.ps1 / start.ps1  installation / lancement en console
installer/               installateur Inno Setup (scribo.iss)
native/                  proccap.cpp, bin/proccap.exe
knowledge/               lexique.yaml, agents.yaml, docs/, voix/ (non versionné)
rpma/
  audio/                 micro, proccap, pistes, mixage MP3
  asr/                   Whisper, VAD
  lexicon/               lexique, codes radio, sigles, phonétique
  speakers/              empreintes, diarisation, association
  rag/                   index des documents
  llm/                   client Ollama, relecture, récap
  report/                Markdown / JSON
  ui/                    serveur FastAPI et interface
  bureau.py              lancement par le raccourci, mises à jour
  updater.py, sysreq.py  mises à jour, configuration requise
tools/                   jeu de test, bancs d'essai, publication, logo
tests/                   tests (pytest)
reunions/                vos réunions (non versionné)
```
