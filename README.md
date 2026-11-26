# Scribo

_Le greffier de vos réunions RP : enregistre, transcrit et rédige le récap des avis, 100 % en local._
_(anciennement « RP Meeting Assistant »)_

Assistant de réunion **100 % local** pour le jeu de rôle GTA RP (serveur Baylife : LSPD, LSSD, EMS…).
Il capte **votre micro** et **uniquement l'audio d'un processus choisi** (FiveM par défaut, Discord en option),
transcrit en français en quasi temps réel avec le vocabulaire RP, reconnaît les agents qui parlent,
puis rédige un **compte rendu** : résumé, décisions, tâches, et une section **par agent**.

> ⚠️ **Consentement.** Prévenez **toujours** tous les participants qu'ils sont enregistrés et respectez
> le règlement du serveur RP. L'interface exige de cocher « J'ai prévenu les participants » avant le premier
> enregistrement, et ce rappel figure en tête de chaque compte rendu. Les enregistrements restent sur votre PC :
> aucun son ni texte n'est envoyé sur Internet (seuls les modèles sont téléchargés à l'installation).

> 🤖 **Finir l'installation avec Claude Code en local** : ouvrez Claude Code dans ce dossier sur le PC Windows
> et demandez-lui : *« Suis les instructions de docs/A_FAIRE_EN_LOCAL.md »*. Il installera, testera, mesurera
> et réglera l'outil étape par étape (il vous sollicitera pour le jeton Hugging Face, FiveM et les tests de voix).

---

## Sommaire
1. [Ce que fait l'outil](#1-ce-que-fait-loutil)
2. [Installation](#2-installation)
3. [Utilisation](#3-utilisation)
4. [Lexique, agents, documents](#4-lexique-agents-documents)
5. [Architecture et choix techniques](#5-architecture-et-choix-techniques)
6. [Tests, jeu de test et bancs d'essai](#6-tests-jeu-de-test-et-bancs-dessai)
7. [Impact sur le jeu (performances)](#7-impact-sur-le-jeu-performances)
8. [Dépannage](#8-dépannage)
9. [Structure du projet](#9-structure-du-projet)

---

## 1. Ce que fait l'outil

**Mode par défaut : enregistrement seul.** Pendant la réunion l'outil enregistre l'audio, sans rien transcrire ni
charger sur le GPU (le jeu garde toutes ses ressources). À l'arrêt, la passe finale transcrit précisément tout
l'enregistrement puis rédige le compte rendu. Constaté en jeu (26/11/2026) : la transcription en direct, qui
partageait le GPU avec FiveM, prenait jusqu'à 24 s de retard et produisait des fragments faux, alors que la passe
finale sur le même audio était correcte. Le direct reste disponible (`asr.live.activer: true`).

| Étape | Pendant la réunion | Après la réunion (passe finale) |
|---|---|---|
| Capture | Micro (WASAPI) + loopback **par processus** (FiveM), deux pistes synchronisées, brut FLAC conservé | — |
| Transcription | Aucune par défaut. Direct facultatif : fragments coupés par VAD Silero | Whisper **large-v3**, beam 5, horodatage au mot |
| Intervenants | Piste micro = vous (100 %) | Diarisation (pyannote ou repli) + empreintes vocales + indices « ici 59 » |
| Vocabulaire | — | Correction lexique (« lspidi » → LSPD, « dix-treize » → 10-13) + relecture LLM avec lexique et documents (RAG) |
| Récap | — | LLM local (Ollama, gemma4:12b) : une ligne par agent évoqué, « **Avis 59** (favorable) : … », + autres points ; boutons « Copier pour Discord » (messages de 2000 caractères max) et « Copier pour Google Docs » (gras et listes conservés). Compte rendu détaillé en option (`llm.compte_rendu_detaille: true`) |

Chaque réunion traitée a aussi une **version d'écoute MP3** (micro + jeu mélangés, niveaux équilibrés,
`audio/reunion.mp3`) : lecteur dans « Réunions passées », clic sur une ligne de transcription pour l'écouter,
bouton ▶ pour reconnaître la voix de chaque intervenant avant de le renommer. Les FLAC restent la référence.

Whisper (large-v3) transcrit mot à mot ; le LLM (gemma4) relit la transcription avec le lexique et rédige le récap.
Les participants (Sergents-Chefs) **donnent un avis** : le récap indique le sens de l'avis tel qu'il est dit
(favorable / défavorable / réservé / non tranché), jamais une montée actée.

Livrables dans `reunions/AAAA-MM-JJ_HHMM/` :
- `compte_rendu.md` / `.json` : participants, résumé, décisions, tâches (qui / quoi / échéance), points à suivre,
  **section par agent** (interventions clés, positions, tâches confiées, codes/procédures cités), glossaire,
  transcription complète ;
- `transcription.md` / `.json` : transcription horodatée avec intervenants (texte brut Whisper conservé) ;
- `audio/micro.flac`, `audio/application.flac` : pistes brutes (retraitement possible à tout moment) ;
- `perf.csv`, `meta.json`, `locuteurs.json`, `corrections_llm.json`, `direct.jsonl`.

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

Référence mesurée : RTX 4080 SUPER 16 Go, Ryzen 7 7800X3D, 64 Go : réunion d'1 h traitée en ~4-5 min. En dessous du recommandé, Scribo fonctionne mais le traitement après la réunion est plus long ; en dessous du minimum, il peut être très lent ou planter.

L'installateur vérifie le PC avant de télécharger quoi que ce soit, et l'app affiche le niveau du PC dans
« État » (avec un avertissement si la configuration est en dessous du recommandé). Détail : `python -m rpma.sysreq`.

### Le plus simple : l'installateur
Téléchargez **`Installer Scribo.cmd`** depuis la [dernière version](https://github.com/etomit/Scribo/releases/latest)
et double-cliquez dessus (Windows peut demander « Informations complémentaires » → « Exécuter quand même »).
Il télécharge Scribo dans `C:\Scribo` (modifiable), puis lance `install.ps1` (20 à 60 min : Python, modèles d'IA).
Un raccourci **Scribo** est créé sur le Bureau et dans le menu Démarrer.

### Mises à jour automatiques
À chaque lancement par le raccourci, si Internet répond, Scribo demande à GitHub la dernière version **publiée**
(dépôt public `etomit/Scribo`) ; si elle est plus récente, il la télécharge, l'installe (petite fenêtre « mise à
jour… ») et redémarre. Pendant l'utilisation, un bandeau signale une nouvelle version (« Mettre à jour et
redémarrer », jamais pendant une réunion). Après la mise à jour, l'interface affiche ce qui a changé.
- Jamais touchés : réunions, voix, documents, modèles, environnement Python.
- `config.yaml`, `knowledge/agents.yaml`, `knowledge/lexique.yaml` : remplacés seulement si vous ne les avez pas
  modifiés ; sinon les vôtres sont gardés et la nouvelle version est déposée à côté (`….nouvelle-version`).
- Aucune donnée envoyée (simple lecture sur GitHub). Désactivable : `mises_a_jour.actives: false`.
- Une installation qui est un dépôt git (PC de développement) n'est jamais mise à jour automatiquement.

### Publier une version (développeur)
```powershell
.\.venv\Scripts\python.exe tools\publier_version.py 1.1.0 "Ce qui change, en une phrase"
```
Le script vérifie que tout est commité, met la version à jour, étiquette `v1.1.0`, fabrique le zip (sans
`CLAUDE.md`, `docs/`, `tests/` ni les documents internes `knowledge/docs/`) et crée la release publique avec
l'installateur. Les fichiers personnels non commités (vos agents…) ne sont jamais publiés.

### Installation manuelle — prérequis
- Windows 11 (ou Windows 10 **2004+**, build 19041 — nécessaire pour la capture par processus).
- GPU NVIDIA avec pilote récent (le script vérifie la version CUDA supportée par le pilote).
- ~30 Go libres (modèles ≈ 20 Go).
- Un compte [Hugging Face](https://huggingface.co) (gratuit) pour la diarisation pyannote.

### Étapes
1. Copiez le projet dans `C:\RPMeetingAssistant` (ou clonez le dépôt).
2. **Hugging Face** (une seule fois) : créez un jeton *Read* sur https://huggingface.co/settings/tokens, puis,
   connecté avec ce compte, acceptez les conditions de :
   - https://huggingface.co/pyannote/speaker-diarization-community-1
   - https://huggingface.co/pyannote/wespeaker-voxceleb-resnet34-LM
3. Dans PowerShell, dans le dossier du projet :
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\install.ps1
   ```
   Le script (journal dans `install.log`) :
   - vérifie Windows, l'espace disque, le pilote NVIDIA et la version CUDA ;
   - installe via `winget` si absent : **uv**, **ffmpeg**, **Ollama**, Visual C++ Redistributable ;
   - crée l'environnement isolé `.venv` (Python 3.12) ;
   - installe **PyTorch CUDA** (variante cu132 → cu126 selon le pilote), puis les dépendances, et fige les
     versions exactes dans `requirements.lock.txt` (réinstallation identique ensuite) ;
   - vérifie que CTranslate2 (faster-whisper) voit le GPU, ajoute cuBLAS/cuDNN si besoin ;
   - vérifie le module natif `native\bin\proccap.exe` (fourni précompilé ; `-Recompiler` pour le reconstruire) ;
   - demande le jeton Hugging Face (saisie masquée) et le range dans le **Gestionnaire d'identifiants Windows**
     (service « RPMeetingAssistant ») — jamais dans le dépôt ni dans un fichier ;
   - télécharge les modèles (Whisper large-v3 et large-v3-turbo, bge-m3, ECAPA, pyannote) et un LLM Ollama
     (premier disponible parmi `ministral-3:14b`, `qwen3:14b`, `gemma3:12b`, `mistral-small3.2:24b`…) ;
   - lance le diagnostic et crée un raccourci sur le Bureau.

Options : `-Token aucun` (sans pyannote), `-ModeleLLM qwen3:14b`, `-SansModeles`, `-SansOllama`, `-Recompiler`,
`-Bancs` (télécharge aussi les modèles des bancs d'essai).

Vérification à tout moment :
```powershell
.\.venv\Scripts\python.exe -m rpma diagnostic --whisper
```

## 3. Utilisation

```powershell
.\start.ps1
```
ou le raccourci « Scribo » du Bureau (sans console). L'interface s'ouvre dans **sa propre fenêtre
Windows** (pywebview + Edge WebView2, intégré à Windows 11), pas dans un onglet du navigateur ; **fermer la fenêtre
quitte l'outil** (confirmation demandée si une réunion est en cours : l'audio déjà capté est conservé). Le serveur
local http://127.0.0.1:7860 tourne derrière (écoute locale uniquement). `start.ps1` force le mode hors ligne
(`HF_HUB_OFFLINE=1`) et démarre Ollama si besoin.
Préférer le navigateur : `.\start.ps1 -Navigateur` ou `interface.fenetre: false` dans `config.yaml`.

### Pendant la réunion
1. **Sources** : choisissez le micro et l'application (FiveM, Discord, ou tout processus qui joue du son 🔊).
   La capture vise l'arborescence du processus racine (`FiveM.exe` → `FiveM_b3258_GTAProcess.exe`, etc.) :
   le chat vocal en jeu est inclus, **le navigateur, la musique ou les notifications ne le sont pas**.
   Si FiveM redémarre (changement de serveur), la capture se reconnecte toute seule.
2. Cochez **« J'ai prévenu les participants »**, puis **Démarrer**.
3. L'audio est enregistré (VU-mètres micro / application pour vérifier que le son arrive). Rien n'est transcrit
   pendant la réunion, sauf si le direct est activé (`asr.live.activer: true`).
4. **Pause** n'enregistre rien pendant la pause. **Arrêter** lance la transcription précise et le compte rendu
   (≈ 4-5 min pour 1 h de réunion), avec une barre de progression ; le résultat apparaît dans « Réunions passées ».

### Raccourcis globaux (jeu au premier plan)
| Raccourci | Action |
|---|---|
| `Ctrl+Alt+N` | Démarrer / arrêter (bip aigu / grave) |
| `Ctrl+Alt+P` | Pause / reprise |

Ils utilisent l'API Windows `RegisterHotKey` (ni droits admin, ni crochet clavier : rien qui ressemble à de la
triche). Le démarrage par raccourci exige d'avoir coché la case de consentement une fois depuis le lancement.
Modifiables dans `config.yaml` (`interface.raccourci_*`).

### Après la réunion
- **Renommer un intervenant** (« Intervenant 2 » → un agent) : la transcription et le compte rendu sont mis à
  jour, et **l'empreinte vocale de l'agent est enrichie** avec cette voix (il sera reconnu la fois suivante).
- **Régénérer le compte rendu** (LLM seul, ~1 min) ou **Retraiter tout** (Whisper + voix + LLM).
- En ligne de commande : `python -m rpma traiter reunions\2026-11-25_2100` / `python -m rpma regenerer …`.

## 4. Lexique, agents, documents

### Ajouter des termes — `knowledge/lexique.yaml`
```yaml
termes:
  - canonique: LSPD
    variantes: ["lspidi", "elle esse pé dé"]   # ce que Whisper risque d'écrire
    definition: Los Santos Police Department     # glossaire + relecture LLM
    categorie: service                           # service|unite|grade|lieu|poste|canal|procedure|terme
    priorite: 10                                 # 10 = injecté en priorité dans le prompt de Whisper
codes_radio:
  - {code: "10-13", signification: Coups de feu tirés}
  - {code: "10-4", signification: Affirmatif, variantes: ["10 cartes"]}
```
- Les **sigles épelés** sont décodés automatiquement (« elle esse pé dé », « el es pi di », « L.S.P.D. »,
  « lspidi ») : inutile de lister toutes les épellations.
- Les **codes radio** en lettres ou en chiffres le sont aussi (« dix-treize », « 10 13 », « ten-four »,
  « onze quarante-quatre », « code quatre », « signal cent »).
- Cas particulier : **10-7 / 10-8 / 10-9** se prononcent comme les nombres 17 / 18 / 19. Ils ne sont convertis
  qu'en contexte radio (« je passe 17 » → « je passe 10-7 », « 18 Vespucci » → « 10-8 Vespucci ») ; « 18 heures »
  ou « 17 agents » restent intacts. Les cas ambigus sont laissés à la relecture LLM.
- Les noms propres (lieux, agents) sont corrigés de façon approximative (rapidfuzz + phonétique française),
  avec un garde-fou : un mot français courant (« matin », « devis »…) n'est jamais remplacé.
- Le fichier est rechargé automatiquement à chaque enregistrement. Onglet **Lexique** de l'interface :
  édition + bouton « Tester » qui montre chaque remplacement et le prompt Whisper généré.

Le lexique fourni reprend les SOP du LSPD (MàJ 25/10/2026), la formation dispatch et le guide législatif
Baylife : codes 10, Code 1-5, signaux, canaux (Sierra, Tango, Yankee…), grades, unités (DOA, HSP, NOOSE, CIR,
K-9…), procédures (RTO, CAD, PPA, GAV, TIG, DEFCON…) et lieux de Los Santos. **Complétez les significations
propres au serveur.**

### Ajouter des agents — onglet « Agents & voix » (ou `knowledge/agents.yaml`)
```yaml
agents:
  - matricule: "59"
    nom: Jordan Kessler
    grade: Officier III
    surnoms: [Jordan, Kessler]
  - matricule: "60"
    nom: Alex Mercier
    moi: true          # VOUS : la piste micro porte ce nom
```
Les agents fournis sont des **exemples** (ils servent au jeu de test) : remplacez-les.

### Inscrire la voix d'un agent
Onglet **Agents & voix** → sélectionnez l'agent → **Enregistrer la voix** (10 à 30 s ; 20 s par défaut).
- Source **Application** (recommandé) : faites parler l'agent **seul** en jeu ; sa voix est captée telle
  qu'elle arrive (radio, proximité), donc dans les mêmes conditions qu'en réunion.
- Source **Micro** ou **Fichier audio** (WAV/FLAC/MP3/OGG).
- Seule la parole est gardée (VAD). L'empreinte (`knowledge/voix/<matricule>_speechbrain.npy`) est un vecteur
  de 192 nombres : on ne stocke pas l'enregistrement lui-même.
- En ligne de commande : `python -m rpma inscrire 59 voix_kessler.wav`.

Réglages (`config.yaml`, section `locuteurs`) : `seuil_similarite` (0,45) en dessous duquel une voix est
« Intervenant N » ; `seuil_fort` (0,62) au-dessus duquel la voix fait foi même si un indice textuel la contredit.

### Documents de référence — `knowledge/docs/`
PDF, DOCX, MD, TXT. Ils sont découpés, vectorisés (bge-m3) et indexés localement (LanceDB) ; la relecture LLM
reçoit les extraits pertinents. Réindexation automatique à chaque modification (reportée à la fin d'une réunion
pour ne pas charger la machine pendant le jeu). Les documents Google fournis ont été importés en Markdown ;
pour les mettre à jour : `python tools\import_gdocs.py` (liens dans `knowledge/sources_google.yaml`).

## 5. Architecture et choix techniques

```
 Micro ──WASAPI──► Piste « micro » ─┐                      ┌─► Whisper turbo (direct) ─► lexique ─► interface
                                    ├─ horloge QPC commune ┤
 FiveM ─proccap.exe─► Piste « app » ┘  (brut FLAC + 16 kHz) └─► VAD Silero ─► empreinte ─► nom (direct)
                                                    │
                        fin de réunion ─────────────┴─► Whisper large-v3 ─► pyannote ─► voix ↔ agents
                                                        ─► lexique ─► LLM+RAG ─► compte rendu (Ollama)
```

| Choix | Pourquoi |
|---|---|
| **Module natif C++ `proccap.exe`** pour la capture par processus | Aucune bibliothèque Python ne gère de façon fiable `ActivateAudioInterfaceAsync` + `PROCESS_LOOPBACK` (pyaudiowpatch ne fait que le loopback global). 200 lignes C++ sans dépendance, flux PCM horodaté (QPC) sur stdout, se termine si Python s'arrête. Fourni compilé (MinGW statique) ; CI GitHub le recompile avec MSVC. |
| **Horloge QPC** pour les deux pistes | `time.perf_counter()` et les horodatages WASAPI utilisent le même compteur : les pistes sont alignées, les silences du jeu (le loopback n'envoie rien) sont comblés. |
| **Deux modèles Whisper** | Direct : *large-v3-turbo* (4 couches de décodeur au lieu de 32, plusieurs fois plus rapide, qualité proche) → latence courte et peu de GPU pendant le jeu. Final : *large-v3* beam 5 = meilleure qualité. À confirmer sur votre PC avec `tools\bench_asr.py` (voir §6). |
| **float16** | Natif sur RTX 40xx ; `int8_float16` si la VRAM manque (le jeu en consomme beaucoup). |
| **Prompt + hotwords** construits depuis le lexique | Sigles et codes en hotwords, phrase naturelle avec noms/lieux en `initial_prompt`, budget en jetons Whisper respecté (~200). |
| **Correction en 2 étages** | Déterministe d'abord (rapide, sûr, testable), LLM ensuite pour les ambiguïtés, avec garde-fous : le LLM ne peut ni réécrire une phrase, ni ajouter un mot inexpliqué, ni inventer un chiffre (voir `rpma/llm/corrector.py`). |
| **pyannote community-1** + **ECAPA** | Diarisation de référence open source (pyannote 4) ; empreintes ECAPA (SpeechBrain, libre d'accès) pour l'inscription et l'identification en direct ; affectation groupes ↔ agents par **algorithme hongrois** (un agent ne prend pas deux voix sauf ressemblance forte). WeSpeaker est disponible (`empreinte: pyannote`) : comparez avec `eval_testset.py --empreinte pyannote`. Sans jeton HF, repli : regroupement hiérarchique des empreintes. |
| **Indices textuels** | « ici Kessler », format radio « Dispatch **de 59** » (59 émet), « Merci Camille » (Camille n'est PAS celle qui parle). Ils nomment un groupe inconnu/faible, sans jamais écraser une correspondance vocale forte. |
| **Échos micro** | Sans casque, la voix des autres sort des haut-parleurs et entre dans le micro : les segments micro qui répètent un segment du jeu au même moment sont supprimés. |
| **VRAM séquentielle** | Pendant le jeu : seulement Whisper turbo (~1,6 Go) + ECAPA (~0,1 Go). Après : large-v3 → déchargé → pyannote → déchargé → bge-m3 → déchargé → LLM. Les 16 Go ne sont jamais partagés entre deux gros modèles. |
| **LLM** | Ollama, modèle 12-24 B quantifié Q4. Défaut : le premier disponible à l'installation ; comparez avec `tools\bench_llm.py` (qualité mesurée sur le jeu de test, pas un a priori). |
| **Résumé hiérarchique** | Morceaux de ~5 000 jetons → extraction JSON (schéma strict, champ `certitude`) → fusion. Une réunion d'une heure ≈ 4 morceaux + 1 fusion. |
| **FastAPI + page HTML** | Plus léger que Gradio, WebSocket pour le direct, aucune dépendance JavaScript externe. |

Confidentialité : aucune télémétrie (HF, pyannote/OpenTelemetry, etc. coupés dans `rpma/env.py`), mode hors
ligne au lancement, interface sur 127.0.0.1 uniquement.

## 6. Tests, jeu de test et bancs d'essai

```powershell
.\.venv\Scripts\python.exe -m pytest -q                          # 164 tests unitaires (lexique, codes, voix, rapport…)
.\.venv\Scripts\python.exe tools\make_testset.py                 # (re)génère le jeu de test
.\.venv\Scripts\python.exe tools\eval_testset.py --direct        # WER avant/après lexique, noms, latence
.\.venv\Scripts\python.exe tools\bench_asr.py                    # large-v3 vs turbo, float16 vs int8
.\.venv\Scripts\python.exe tools\bench_llm.py --pull --heure     # LLM : qualité × temps sur 1 h simulée
.\.venv\Scripts\python.exe tools\test_isolation.py               # seul FiveM est capté (bip « intrus »)
```

**Jeu de test** (`tests/data/testset`, généré localement avec les voix françaises Piper) : une réunion de
~100 s à **4 voix** (vous au micro + 3 agents côté jeu dont une partie avec **effet radio** et un chevauchement),
contenant « èl èsse pi di » (LSPD), « dix-treize », « dix trente-deux », « dix-quatre-vingts », « signal onze »,
« je passe dix-sept », LSMC, LSSD, DEFCON, PPA, CIR, Vespucci, Bolingbroke… plus 20 s d'inscription par agent.
C'est une validation de la chaîne ; pour une mesure réaliste, enregistrez une vraie réunion test (2-3 personnes)
et comparez à une transcription manuelle.

Résultats mesurés pendant le développement (conteneur Linux **sans GPU**, Whisper en int8 sur CPU, sans pyannote
ni LLM) : voir `docs/BENCHMARKS.md`. **Les chiffres sur votre RTX 4080 Super restent à produire** avec les
commandes ci-dessus : ils s'ajoutent automatiquement à `docs/BENCHMARKS.md`. Ensuite, ajustez `config.yaml`
(`asr.modele_live`, `asr.modele_final`, `asr.compute_type`, `llm.modele`) en fonction des mesures.

Critères de réussite et comment les vérifier :

| Critère | Vérification |
|---|---|
| Seuls le micro et le processus choisi sont captés | `tools\test_isolation.py` (bip joué par un autre processus absent de la capture) |
| « lspidi » → LSPD, « dix-treize » → 10-13 | `pytest` + `eval_testset.py` (section `criteres`) |
| Agents inscrits nommés dans ≥ 90 % des segments, moi 100 % | `eval_testset.py` (section `intervenants`) |
| Latence du direct de quelques secondes | `eval_testset.py --direct` et `meta.json → latence_direct_s` de chaque réunion |
| Compte rendu en quelques minutes pour 1 h | `meta.json → qualite.duree_traitement_s` ; `bench_llm.py --heure` |
| Installation sur machine propre | `install.ps1` (journal `install.log`) |

## 7. Impact sur le jeu (performances)

Chaque réunion enregistre `perf.csv` (toutes les 2 s : CPU système, CPU de l'outil, RAM, utilisation GPU, VRAM
totale/outil, CPU du jeu) et un résumé (moyenne/max) dans `meta.json → performance`.
Mesures prévues par conception :
- l'outil tourne en priorité **inférieure à la normale** et limite PyTorch à 4 threads (`performance.threads_cpu`) ;
- par défaut (enregistrement seul), **aucun modèle n'est chargé pendant la réunion** : capture et écriture FLAC
  uniquement (quelques % d'un cœur CPU) ;
- avec le direct activé (`asr.live.activer: true`), Whisper large-v3 + ECAPA occupent la VRAM pendant le jeu.
  Mesuré en jeu sur FiveM (26/11/2026) : GPU 71 % en moyenne, latence p90 15 s ; d'où le mode par défaut ;
- la réindexation des documents et la passe finale n'ont lieu qu'après la réunion.

Pour documenter l'impact réel : lancez une session de 10 min en jeu, puis comparez les FPS (overlay NVIDIA
`Alt+R` ou RTSS) avec/sans l'outil et reportez `meta.json → performance` dans `docs/BENCHMARKS.md`.

## 8. Dépannage

| Problème | Solution |
|---|---|
| `proccap` : `ActivateCompleted 0x80070057` ou rien n'est capté | Windows antérieur à 2004, ou le PID n'est pas celui du jeu : cliquez ↻ dans Sources ; vérifiez avec `python -m rpma capture-test --cible fivem` (le jeu doit produire du son). |
| La capture FiveM est muette | FiveM doit jouer du son sur la sortie Windows normale. Si vous utilisez une sortie « exclusive » ou un casque virtuel, désactivez le mode exclusif (Panneau de configuration Son → Propriétés → Avancé). |
| Aucun micro / micro muet | Paramètres Windows → Confidentialité → Microphone → « Autoriser les applications de bureau ». Choisissez le bon micro dans Sources ou `audio.micro.peripherique`. |
| `CUDA indisponible pour CTranslate2` / `cublas64_*.dll` / `cudnn*.dll` introuvable | `python -m rpma diagnostic --whisper`. Relancez `install.ps1` (il ajoute `nvidia-cublas`/`nvidia-cudnn`). Mettez à jour le pilote NVIDIA. |
| `torch.cuda.is_available() == False` | `uv pip uninstall torch torchaudio` puis relancez `install.ps1`. |
| pyannote : 401/403, « gated » | Acceptez les conditions des deux modèles (§2) avec le compte du jeton, puis `python -m rpma token` et `install.ps1 -SansOllama`. |
| « Intervenant N » au lieu d'un agent | Inscrivez la voix via **Application** (conditions réelles), plus longue (30 s) ; ou renommez après coup (l'empreinte s'améliore). Baissez `seuil_similarite` (0,40) si les agents sont souvent manqués, remontez-le s'ils sont confondus. |
| Un terme reste mal écrit | Onglet Lexique → « Tester » avec la phrase fautive, ajoutez la forme fautive dans `variantes`. |
| Compte rendu vide / « Ollama n'était pas lancé » | `ollama serve`, `ollama list`, puis « Régénérer ». Modèle absent : `ollama pull <modèle>` et `python -m rpma choisir-llm <modèle>`. |
| Le LLM est lent / sature la VRAM | Prenez un modèle plus petit (`qwen3:14b`, `gemma3:12b`) ou réduisez `llm.contexte` à 8192. |
| Raccourci sans effet | Un autre logiciel l'utilise (message dans le journal de l'interface) : changez-le dans `config.yaml`. |
| Le jeu saccade | `asr.live.activer: false` ou `compute_type: int8_float16`, `performance.threads_cpu: 2`. |
| Port 7860 occupé | `interface.port` dans `config.yaml`. Après fermeture de la fenêtre, l'outil met quelques secondes à libérer le port. |
| Fenêtre blanche ou absente | Runtime Edge WebView2 manquant (normalement intégré à Windows 11) : `.\start.ps1 -Navigateur`, ou réinstaller WebView2. |
| Script bloqué « exécution de scripts désactivée » | `powershell -ExecutionPolicy Bypass -File .\install.ps1` |

Journaux : `data/rpma.log` (interface), console de `start.ps1`, `install.log`, et fichiers de chaque réunion.

## 9. Structure du projet

```
config.yaml              configuration unique, commentée
install.ps1 / start.ps1  installation reproductible / lancement (console)
rpma/bureau.py          lancement depuis le raccourci du Bureau (pythonw, sans console)
native/                  proccap.cpp (capture par processus), build.ps1, bin/proccap.exe
knowledge/               lexique.yaml, agents.yaml, docs/ (SOP, formations…), voix/ (empreintes, non versionnées)
rpma/
  audio/                 micro WASAPI, pilote proccap, pistes horodatées, liste des processus
  asr/                   moteur Whisper, segmentation VAD en continu
  lexicon/               lexique, codes radio, sigles épelés, phonétique, prompt Whisper
  speakers/              empreintes, inscription, diarisation pyannote, association, indices textuels
  rag/                   extraction, index bge-m3 + LanceDB, surveillance du dossier
  llm/                   client Ollama, relecture, résumé hiérarchique
  report/                Markdown/JSON, glossaire
  meeting.py             session en direct ; postprocess.py : passe finale
  ui/                    serveur FastAPI + page web ; static/ : logo.png, rpma.ico (logo : tools/make_logo.py)
tools/                   jeu de test, évaluation, bancs d'essai, test d'isolation, import Google Docs
tests/                   tests unitaires (pytest)
reunions/                comptes rendus (non versionnés)
```

Licence : usage personnel. Les documents du dossier `knowledge/docs` appartiennent à leurs auteurs (serveur
Baylife) : ne publiez pas ce dépôt.
