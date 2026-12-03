<p align="center">
  <img src="images/logo.png" alt="Logo Scribo" width="96" height="96">
</p>

<h1 align="center">Scribo</h1>

<p align="center">
  <b>Les comptes rendus de réunion par IA, sans que rien ne quitte votre PC.</b><br>
  Scribo enregistre vos réunions (Teams, Zoom, Google Meet, Discord… n'importe quelle application), sait qui parle,<br>
  transcrit tout et rédige le compte rendu : résumé, décisions, actions à mener.
  <b>Tout tourne en local : pas de cloud, pas d'abonnement, aucune donnée envoyée.</b>
</p>

<p align="center">
  <a href="https://github.com/etomit/Scribo/releases/latest"><img alt="Dernière version" src="https://img.shields.io/github/v/release/etomit/Scribo?label=t%C3%A9l%C3%A9charger&color=1b3a8a"></a>
  <a href="LICENSE"><img alt="Licence MIT" src="https://img.shields.io/badge/licence-MIT-green"></a>
  <img alt="Windows 10/11" src="https://img.shields.io/badge/Windows-10%20%7C%2011-0078D6">
  <img alt="100 % local" src="https://img.shields.io/badge/donn%C3%A9es-100%25%20locales-f2c230">
  <a href="https://github.com/etomit/Scribo/stargazers"><img alt="Étoiles GitHub" src="https://img.shields.io/github/stars/etomit/Scribo?style=social"></a>
</p>

<p align="center">
  <a href="README.md">English</a> · <b>Français</b> ·
  <a href="https://github.com/etomit/Scribo/releases/latest">⬇ Télécharger pour Windows</a> ·
  <a href="CHANGELOG.md">Nouveautés</a> ·
  <a href="https://etomit.github.io/scribo-navigateur/">Essayer la version navigateur</a>
</p>

<p align="center">
  <img src="images/2-compte-rendu.png" alt="Compte rendu rédigé par Scribo après une réunion" width="900">
</p>

---

## Pourquoi Scribo ?

Les assistants de prise de notes en ligne (Otter, Fireflies, Copilot, Gemini…) envoient vos réunions sur les
serveurs d'un tiers. C'est un problème pour un comité de direction, un entretien RH, un appel client, un échange
juridique ou médical, et plus largement pour toute organisation soumise au RGPD et à la confidentialité.

**Scribo fait le même travail sur votre propre machine.** L'audio, les transcriptions et les comptes rendus restent
sur votre disque. Internet ne sert qu'une fois, pour télécharger les modèles d'IA, puis à vérifier les mises à jour
(désactivable).

| | Assistants en ligne | **Scribo** |
|---|---|---|
| Où part votre audio | Serveurs de l'éditeur | **Uniquement votre PC** |
| Un robot rejoint l'appel | Souvent | **Jamais** : Scribo écoute le son de l'application |
| Applications compatibles | Plateformes prévues | **Toute application Windows** (Teams, Zoom, Meet, Discord, Webex…) |
| Prix | Abonnement mensuel par utilisateur | **Gratuit et open source** |
| Votre vocabulaire (sigles, produits, clients) | Limité | **Lexique personnalisé + vos documents** |

## Fonctionnalités

- 🎙 **Enregistre votre micro et une seule application.** Choisissez Teams, Zoom, votre navigateur ou n'importe
  quel logiciel : Scribo ne capte que lui (ni votre musique, ni vos notifications), grâce à la capture audio par
  processus de Windows.
- 🏢 **En ligne ou en salle.** Pour une réunion en présentiel, choisissez *En présentiel* : Scribo enregistre la
  salle avec un seul micro (celui du PC, un micro USB ou de conférence) et sépare quand même les voix, la vôtre
  comprise.
- 🗣 **Sait qui parle.** Enregistrez une fois la voix de chaque collègue (20 secondes) : chaque phrase porte ensuite
  le bon nom. Vous, vous êtes reconnu par votre micro.
- 📝 **Transcription précise** avec Whisper large-v3, renforcée par un **lexique** de vos sigles, produits et clients,
  et par vos **documents de référence** (recherche locale, RAG) : « k p i » devient « KPI » et vos noms de produits
  sont bien écrits.
- 📋 **Rédige le compte rendu** avec une IA locale (Ollama) : résumé, décisions, actions avec responsable et
  échéance. Un clic pour le copier dans **Google Docs**, Word, Notion, Slack, Teams ou Discord.
- 🧩 **Modèles personnalisables** : récap court, compte rendu détaillé, comité de direction, point client,
  **grille d'entretien d'embauche** remplie mot pour mot… Le texte exact envoyé à l'IA est affiché, et les modèles
  s'exportent et se partagent.
- 🔒 **Consentement intégré** : Scribo vous demande de confirmer que les participants sont prévenus avant chaque
  enregistrement, et chaque compte rendu rappelle de relire le texte de l'IA.
- ⚙ **Paramètres réunis** : langue de l'interface (français / anglais), thème, type de réunion par défaut, micro et
  application préférés, modèle par défaut, raccourcis clavier globaux (démarrer, pause, arrêter depuis n'importe
  quelle application), mises à jour automatiques.

<p align="center">
  <img src="images/1-enregistrement.png" alt="Enregistrement d'une réunion Microsoft Teams" width="900">
</p>

<p align="center">
  <img src="images/6-presentiel.png" alt="Mode présentiel : un seul micro pour toute la salle" width="700">
</p>

## Cas d'usage

- **Direction et équipes projet** : comités de direction, points hebdomadaires, comités de pilotage, avec décisions
  et actions prêtes à diffuser dès la fin de la réunion.
- **RH et recrutement** : entretiens retranscrits mot pour mot dans votre propre grille, sans confier les réponses
  des candidats à un tiers.
- **Commercial et relation client** : appels clients résumés en besoins, engagements et prochaines étapes.
- **Conseil, juridique, santé, secteur public** : toute réunion dont le contenu ne doit pas sortir de l'organisation.

## Installation

1. Téléchargez **`Scribo-Setup-vX.Y.Z.exe`** dans la [dernière version](https://github.com/etomit/Scribo/releases/latest).
2. Double-cliquez dessus. Si Windows affiche « Windows a protégé votre ordinateur », cliquez sur
   **Informations complémentaires** puis **Exécuter quand même** (l'installateur n'est pas encore signé).
3. L'assistant vérifie votre PC, installe Scribo puis télécharge les modèles d'IA (**20 à 60 minutes**, une seule
   fois). Ensuite, Scribo se met à jour tout seul.

Désinstallation : *Paramètres Windows › Applications › Scribo*.

> Pas de carte NVIDIA, ou rien à installer ? Essayez **[Scribo dans le navigateur](https://etomit.github.io/scribo-navigateur/)** :
> transcription seule, toujours 100 % locale (WebGPU), dans Chrome ou Edge.

## Utilisation en 4 étapes

1. **Participants & voix** : ajoutez-vous (« C'est moi »), puis vos collègues ; enregistrez leur voix
   (20 secondes chacun).
2. **Réunion** : choisissez *En ligne* et l'application à écouter (Teams, Zoom…), ou *En présentiel* pour une
   réunion en salle (micro seul). Choisissez le modèle de compte rendu, cochez « J'ai prévenu les participants »,
   puis **Démarrer** (ou `Ctrl+Alt+N` depuis n'importe quelle application).
3. **Arrêtez** à la fin : Scribo transcrit, identifie les voix et rédige le compte rendu (quelques minutes).
4. **Réunions passées** : relisez, corrigez un nom si besoin (Scribo apprend la voix), puis
   **Copier pour Google Docs**.

<p align="center">
  <img src="images/3-modeles.png" alt="Onglet Modèles" width="440">
  <img src="images/4-participants.png" alt="Participants et inscription des voix" width="440">
</p>

<p align="center">
  <img src="images/7-parametres.png" alt="Paramètres : langue, thème, valeurs par défaut, raccourcis, à propos" width="700">
</p>

## Configuration requise

| | Minimum | Recommandé |
|---|---|---|
| Système | Windows 10 (2004) ou 11, 64 bits | Windows 11 |
| Carte graphique | NVIDIA, pilote récent | NVIDIA RTX série 30 / 40 / 50 |
| Mémoire de la carte graphique (VRAM) | 8 Go | 12 à 16 Go |
| Mémoire vive (RAM) | 16 Go | 32 Go |
| Processeur | 6 cœurs | 8 cœurs |
| Espace disque libre | 35 Go | 50 Go sur SSD |

Référence : avec une RTX 4080 SUPER, une réunion d'une heure est traitée en 4 à 5 minutes.
Une carte graphique **NVIDIA** est indispensable pour l'application de bureau.

## Vie privée et consentement

- **100 % local** : l'audio, la transcription et les comptes rendus restent sur votre PC. Aucun compte, aucune
  télémétrie.
- **Prévenez toujours les participants** qu'ils sont enregistrés, et respectez les règles qui s'appliquent à vous
  (RGPD, règlement intérieur, droit local). Scribo vous le demande avant chaque enregistrement.
- Les comptes rendus sont rédigés par une IA : **relisez-les avant de les diffuser**.

## Sur quoi Scribo est basé

Scribo assemble des briques open source reconnues, qui tournent toutes sur votre machine :

| Rôle | Technologie |
|---|---|
| Transcription de la parole | [Whisper](https://github.com/openai/whisper) large-v3 via [faster-whisper](https://github.com/SYSTRAN/faster-whisper) / CTranslate2, accéléré par la carte graphique (CUDA) |
| Détection de la parole | [Silero VAD](https://github.com/snakers4/silero-vad) |
| Qui parle ? | [pyannote.audio](https://github.com/pyannote/pyannote-audio) (séparation des voix) et [SpeechBrain](https://speechbrain.github.io/) ECAPA (empreintes vocales) |
| Rédaction du compte rendu | IA locale avec [Ollama](https://ollama.com) (modèle Gemma de Google par défaut) |
| Recherche dans vos documents | [bge-m3](https://huggingface.co/BAAI/bge-m3) + [LanceDB](https://lancedb.com) |
| Capture du son d'une seule application | API Windows « process loopback » (WASAPI), petit module natif en C++ |
| Interface | Python, [FastAPI](https://fastapi.tiangolo.com), fenêtre Edge WebView2 |
| Installateur | [Inno Setup](https://jrsoftware.org/isinfo.php) |

## Questions fréquentes

**Un robot rejoint-il mon appel Teams ou Zoom ?** Non. Scribo capte le son de l'application sur votre PC, comme
votre casque l'entend. Personne ne voit de participant en plus : prévenez-les donc vous-même.

**Ça marche pour une réunion en salle ?** Oui : choisissez *En présentiel*. Posez le PC ou un micro de
conférence au centre de la table, et inscrivez la voix de chacun (la vôtre aussi) pour que Scribo mette les
bons noms.

**Le son de ma musique ou de mon navigateur sera-t-il enregistré ?** Non : seule l'application choisie est captée,
plus votre micro.

**Scribo ralentit-il mon PC pendant l'appel ?** Pendant la réunion, Scribo se contente d'enregistrer (très peu de
ressources). Le travail lourd est fait après l'arrêt.

**Quelqu'un est mal reconnu ?** Dans *Réunions passées*, écoutez l'extrait et choisissez la bonne personne : Scribo
apprend sa voix pour la prochaine fois.

**Un mot est mal écrit (sigle, produit, client) ?** Ajoutez-le dans l'onglet *Lexique* ; la correction s'applique
aux prochaines réunions (et à celles que vous régénérez).

## Contribuer

Les tickets et pull requests sont bienvenus, en particulier pour l'**interface et les comptes rendus en anglais**,
la capture sous macOS / Linux et les cartes graphiques AMD / Intel. Voir [CONTRIBUTING.md](CONTRIBUTING.md).

Si Scribo vous fait gagner du temps, **une ⭐ sur GitHub aide beaucoup** : c'est ainsi que d'autres équipes
découvrent le projet.

## Licence

[MIT](LICENSE) © etomit

---

<p align="center"><sub>Scribo n'est affilié ni à Microsoft, ni à Zoom, ni à Google, ni à Discord, ni à aucune application qu'il permet d'enregistrer.</sub></p>
