# Nouveautés de Scribo

Scribo se met à jour tout seul au lancement (si Internet répond). Voici ce qui a changé à chaque version.

## 1.4.3 — 3 décembre 2026
**Paramètres** (roue crantée à droite de la bannière)
- Langue de l'interface : français ou anglais (bascule immédiate).
- Thème, type de réunion par défaut (en ligne / présentiel), micro et application préférés, modèle de compte
  rendu par défaut, mises à jour automatiques.
- Raccourcis clavier modifiables au même endroit ; « À propos » : version, modèles d'IA, licence MIT.

## 1.4.2 — 3 décembre 2026
**Réunions en présentiel**
- Nouveau choix « Type de réunion » : *En ligne* (micro + application, comme avant) ou *En présentiel* (micro
  seul). En salle, tout le monde parle dans le même micro : Scribo sépare les voix de cette piste et reconnaît
  chaque participant inscrit, vous compris (inscrivez aussi votre voix, ou renommez-vous une fois : Scribo
  l'apprend). Le raccourci clavier reprend le dernier type de réunion choisi.

**Scribo s'ouvre à tous les usages professionnels**
- Présentation générale : réunions d'équipe, comités de direction, entretiens, appels clients.
- Applications proposées par défaut : Microsoft Teams, Zoom, navigateur (Google Meet, Teams web…) et Discord.
- Onglet « Participants & voix » (identifiant, nom, fonction, service, équipe) à la place du vocabulaire propre
  à une communauté.
- Lexique d'exemple orienté entreprise (CODIR, KPI, RGPD…) et nouvelle clé `contexte` dans `lexique.yaml` :
  une phrase qui décrit vos réunions, reprise par la transcription et par la relecture de l'IA.
- Les codes radio ne sont plus ajoutés d'office : seuls ceux déclarés dans votre lexique sont utilisés.
- Documentation en anglais et en français, licence MIT.

## 1.4.0 — 27 novembre 2026
**Entretiens** (corrigés après un entretien réel de 23 min)
- **Relances** : elles étaient presque toutes perdues. L'IA indique seulement où chaque question de la trame a
  été posée ; Scribo range ensuite lui-même la réponse du candidat et chaque relance (« matricule - question : »
  en gras, puis la réponse). Les « ok », « très bien » des recruteurs et les échanges hors entretien (organisation,
  formulaire…) ne sont plus recopiés.
- Mots coupés entre deux personnes remis à leur place (« … de moi. Je » / « pense qu'on… »), « j 'ai » recollé.
- **Couleurs du CAD** conservées : dans Scribo, pour Google Docs, et en recollant dans le CAD (bouton
  « Copier pour le CAD »). Relances en gras de la couleur du texte (lisibles en thème sombre).

**Voix superposées** : quand deux personnes parlent en même temps, Scribo ne crée plus un intervenant de plus ;
le passage revient à la personne reconnue dont la voix est la plus proche, et un bout de phrase coupé revient à
celui qui parlait.

**Correction** : la relecture par l'IA recopiait parfois « Candidat — Nom : » dans le texte.

**Traitement beaucoup plus rapide si le jeu reste ouvert** : la transcription saturait la mémoire de la carte
graphique et devenait 15 à 20 fois plus lente (22 min de traitement pour un entretien de 23 min). Elle s'adapte
maintenant à la mémoire libre : 27 à 38 s au lieu de 17 min pour la même piste.

## 1.3.1 — 27 novembre 2026
**Corrections**
- Certains nombres prononcés après un code (« dix-sept cents… ») faisaient échouer le traitement de la réunion.
- Après le rechargement du lexique, les grades étaient encore lus avec l'ancienne liste.

**Allègement**
- La transcription en direct, désactivée depuis les mesures en conditions réelles (retard et charge de la carte
  graphique), est retirée : Scribo enregistre pendant la réunion et transcrit à l'arrêt, comme avant.
- Le réglage « compte rendu détaillé » de config.yaml est retiré : le modèle « compte rendu » fait la même chose.
- Code relu de bout en bout : doublons regroupés, code inutilisé supprimé (environ 1 000 lignes de moins), sans
  changement de comportement.
- Textes de l'installateur plus généraux.

## 1.3.0 — 27 novembre 2026
**Nouveautés**
- **Onglet Modèles** : choisissez ce que l'IA rédige après l'enregistrement. Chaque modèle se règle comme un
  formulaire en texte normal (situation, qui parle, parties à écrire, consignes) et le texte exact envoyé à l'IA
  est affiché. Le modèle se choisit au démarrage de la réunion, ou après coup avec « Régénérer ».
- **Documents à trous** (ex. entretien) : avant, l'IA prépare les questions à partir d'une fiche collée ; après,
  elle y place les réponses **mot pour mot** (hésitations comprises), relances au format
  « matricule - question : » en noir et gras. Les couleurs du document Google Docs d'origine sont conservées.
- **Partage de modèles** : *Exporter* un modèle en fichier `.yaml`, que vos amis ajoutent avec *Importer…*.
- **Voix** : en entretien, un seul candidat est reconnu, les autres participants par leur voix ; renommage
  « Le candidat ».
- **Thème** clair, sombre ou comme Windows (en haut à droite).
- **Raccourcis clavier modifiables** depuis l'interface (bouton « Modifier » à côté des raccourcis) : appuyez sur
  la combinaison voulue, elle est enregistrée et active tout de suite.

**Confidentialité**
- Aucun modèle ni document personnel n'est livré avec Scribo : la version publique contient seulement un
  « Compte rendu simple » ; vos modèles restent chez vous (dossier `knowledge/modeles`, jamais touché par les
  mises à jour).

**Améliorations**
- L'installateur peut désormais être signé (disparition de l'avertissement « Éditeur inconnu » de Windows dès
  qu'un certificat de signature est disponible).
- Interface allégée (textes d'aide superflus retirés, bandeau de consentement plus court).
- Meilleure correction des codes et sigles mal entendus par la transcription.

## 1.2.0 — 27 novembre 2026
- Vrai installateur Windows (`Scribo-Setup.exe`) : vérification du PC, copie du programme puis installation
  des modèles d'IA avec la progression dans l'assistant.
- Corrections de l'installation des modèles ; textes plus courts.

## 1.1.0 — 26 novembre 2026
- Vérification de la configuration du PC (dans l'installateur et dans l'application).
- Configuration requise (minimum / recommandée) affichée au téléchargement.

## 1.0.1 — 26 novembre 2026
- Liste d'agents vide au premier lancement : ajoutez-vous dans *Agents & voix*.
- Nouvelle fenêtre de mise à jour (Scribo redémarre tout seul).

## 1.0.0 — 26 novembre 2026
Première version publique :
- enregistrement du micro et du son d'une seule application (Discord, jeu…) ;
- transcription en français avec un lexique personnalisable (sigles, noms, codes) ;
- reconnaissance des intervenants par leur voix ;
- récap des avis prêt pour Discord / Google Docs ;
- écoute des réunions (MP3) et renommage des intervenants par extrait audio ;
- raccourcis clavier utilisables en plein jeu, mises à jour automatiques.
