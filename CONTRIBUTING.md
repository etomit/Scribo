# Contributing to Scribo · Contribuer à Scribo

**English** — Thanks for your interest! Bug reports, ideas and pull requests are welcome.

- **Bugs**: open an issue with your Windows version, GPU, Scribo version (top left of the app) and, if possible,
  the log file `data/rpma.log`. Never attach a real meeting recording or transcript.
- **Ideas wanted**: English interface and reports, macOS / Linux audio capture, AMD / Intel GPU support,
  more report templates (board meeting, client call, retrospective…).
- **Pull requests**: keep them focused, describe what you tested, and keep everything local: Scribo must never
  send meeting data to a remote service.

Development setup: clone the repository, then run `install.ps1` in PowerShell (it creates the Python environment and
downloads the models), and start the app with `start.ps1`.

---

**Français** — Merci de votre intérêt ! Signalements, idées et pull requests sont bienvenus.

- **Bugs** : ouvrez un ticket avec votre version de Windows, votre carte graphique, la version de Scribo (en haut à
  gauche) et, si possible, le journal `data/rpma.log`. N'envoyez jamais un vrai enregistrement ni une vraie
  transcription de réunion.
- **Idées recherchées** : interface et comptes rendus en anglais, capture audio sous macOS / Linux, cartes AMD /
  Intel, nouveaux modèles de compte rendu (comité de direction, point client, rétrospective…).
- **Pull requests** : ciblées, avec ce que vous avez testé ; tout doit rester local : Scribo n'envoie jamais de
  données de réunion à un service distant.

Installation de développement : clonez le dépôt, lancez `install.ps1` dans PowerShell (environnement Python et
modèles), puis démarrez l'application avec `start.ps1`.
