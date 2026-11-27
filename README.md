<p align="center">
  <img src="images/logo.png" alt="Logo Scribo" width="96" height="96">
</p>

<h1 align="center">Scribo</h1>

<p align="center">
  <b>Le greffier de vos réunions.</b><br>
  Scribo enregistre vos réunions (Discord, jeu, logiciel de visio…), sait qui parle, transcrit tout en français<br>
  et vous rédige le compte rendu. <b>Tout se passe sur votre PC : rien n'est envoyé sur Internet.</b>
</p>

<p align="center">
  <a href="https://github.com/etomit/Scribo/releases/latest"><b>⬇ Télécharger Scribo pour Windows</b></a> ·
  <a href="CHANGELOG.md">Nouveautés</a> ·
  <a href="#configuration-requise">Configuration requise</a>
</p>

<p align="center">
  <img src="images/1-enregistrement.png" alt="Scribo pendant une réunion" width="900">
</p>

---

## Ce que fait Scribo

- 🎙 **Enregistre votre micro et une seule application.** Choisissez Discord, un jeu ou n'importe quel logiciel :
  Scribo n'écoute que lui, pas le reste de votre PC (ni votre musique, ni votre navigateur).
- 🗣 **Sait qui parle.** Enregistrez une fois la voix de chaque participant : Scribo met ensuite le bon nom sur
  chaque phrase. Vous, vous êtes reconnu par votre micro.
- 📝 **Transcrit en français**, et apprend votre vocabulaire : sigles, noms propres, jargon de votre équipe,
  codes… grâce à un lexique que vous complétez.
- 📋 **Rédige le compte rendu** à la fin : résumé, décisions, actions à mener. Un clic pour le copier dans
  **Discord** ou **Google Docs**.
- 🧩 **Modèles personnalisables** : décidez de ce que l'IA écrit (récap court, compte rendu détaillé, document
  à trous…), et partagez vos modèles avec vos amis (Exporter / Importer).
- ⌨ **Raccourcis clavier** (modifiables) pour démarrer, mettre en pause ou arrêter sans quitter votre jeu ou votre
  logiciel.
- 🌗 Thème clair, sombre ou comme Windows. Mises à jour automatiques.

<p align="center">
  <img src="images/2-compte-rendu.png" alt="Compte rendu d'une réunion" width="900">
</p>

## Installation

1. Téléchargez **`Scribo-Setup-vX.Y.Z.exe`** dans la [dernière version](https://github.com/etomit/Scribo/releases/latest).
2. Double-cliquez dessus. Si Windows affiche « Windows a protégé votre ordinateur », cliquez sur
   **Informations complémentaires** puis **Exécuter quand même** (l'installateur n'est pas signé).
3. L'assistant vérifie votre PC, installe Scribo puis télécharge les modèles d'IA (**20 à 60 minutes**, une seule
   fois). Ensuite, Scribo se met à jour tout seul.

Désinstallation : *Paramètres Windows › Applications › Scribo*.

## Utilisation en 4 étapes

1. **Agents & voix** : ajoutez-vous (« C'est moi »), puis les autres participants ; enregistrez leur voix
   (20 secondes chacun).
2. **Réunion** : choisissez l'application à écouter (Discord, un jeu…) et le compte rendu voulu, cochez
   « J'ai prévenu les participants », puis **Démarrer** (ou `Ctrl+Alt+N`, même en plein jeu).
3. **Arrêtez** à la fin de la réunion : Scribo transcrit, identifie les voix et rédige le compte rendu
   (quelques minutes).
4. **Réunions passées** : relisez, corrigez un nom si besoin, puis **Copier pour Discord / Google Docs**.

<p align="center">
  <img src="images/3-modeles.png" alt="Onglet Modèles" width="440">
  <img src="images/5-theme-sombre.png" alt="Thème sombre" width="440">
</p>

## Configuration requise

| | Minimum | Recommandé |
|---|---|---|
| Système | Windows 10 (2004) ou 11, 64 bits | Windows 11 |
| Carte graphique | NVIDIA, pilote récent | NVIDIA RTX série 30 / 40 / 50 |
| Mémoire de la carte graphique (VRAM) | 8 Go | 12 Go (16 Go pour garder le jeu ouvert) |
| Mémoire vive (RAM) | 16 Go | 32 Go |
| Processeur | 6 cœurs | 8 cœurs |
| Espace disque libre | 35 Go | 50 Go sur SSD |

Référence : avec une RTX 4080 SUPER, une réunion d'une heure est traitée en 4 à 5 minutes.
Une carte graphique **NVIDIA** est indispensable.

## Vie privée et consentement

- **100 % local** : l'audio, la transcription et les comptes rendus restent sur votre PC. Internet ne sert qu'à
  télécharger les modèles d'IA à l'installation et à vérifier les mises à jour.
- **Prévenez toujours les participants** qu'ils sont enregistrés, et respectez les règles du lieu où vous
  enregistrez (serveur, communauté, entreprise).
  Scribo vous le demande avant chaque enregistrement.
- Les comptes rendus sont rédigés par une IA : **relisez-les avant de les diffuser**.

## Sur quoi Scribo est basé

Scribo assemble des outils libres reconnus, qui tournent tous sur votre machine :

| Rôle | Technologie |
|---|---|
| Transcription de la parole | [Whisper](https://github.com/openai/whisper) d'OpenAI (modèle large-v3), via [faster-whisper](https://github.com/SYSTRAN/faster-whisper) / CTranslate2, accéléré par la carte graphique (CUDA) |
| Détection de la parole | [Silero VAD](https://github.com/snakers4/silero-vad) |
| Qui parle ? | [pyannote.audio](https://github.com/pyannote/pyannote-audio) (séparation des voix) et [SpeechBrain](https://speechbrain.github.io/) ECAPA (empreintes vocales) |
| Rédaction du compte rendu | IA locale avec [Ollama](https://ollama.com) (modèle Gemma de Google par défaut) |
| Recherche dans vos documents | [bge-m3](https://huggingface.co/BAAI/bge-m3) + [LanceDB](https://lancedb.com) |
| Capture du son d'une seule application | API Windows « process loopback » (WASAPI), petit module natif en C++ |
| Interface | Python, [FastAPI](https://fastapi.tiangolo.com), fenêtre Edge WebView2 |
| Installateur | [Inno Setup](https://jrsoftware.org/isinfo.php) |

## Questions fréquentes

**Le son de ma musique ou de mon navigateur sera-t-il enregistré ?** Non : seule l'application choisie
(Discord, un jeu…) est captée, plus votre micro.

**Scribo ralentit-il mon jeu ou mon PC ?** Pendant la réunion, Scribo se contente d'enregistrer (très peu de
ressources). Le travail lourd est fait après, une fois la réunion arrêtée.

**Quelqu'un est mal reconnu ?** Dans *Réunions passées*, écoutez l'extrait et choisissez la bonne personne :
Scribo apprend sa voix pour la prochaine fois.

**Un mot est mal écrit (sigle, nom propre) ?** Ajoutez-le dans l'onglet *Lexique* ; la correction s'applique aux prochaines
réunions (et à celles que vous régénérez).

---

<p align="center"><sub>Scribo n'est affilié à aucune des applications qu'il permet d'enregistrer (Discord, jeux…).</sub></p>
