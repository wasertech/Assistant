"""Assistant: Shell: Interface: User

Interface machine du shell : pont entre le kernel xonsh (REPL partagé) et le
REPL prompt_toolkit.

Rôle
----
- Exposer l'interaction utilisateur <-> assistant (saisie, affichage, spinner).
- Traduire les intentions shell en événements consommés par l'orchestrateur.
- Gérer le cycle de vie du prompt (affichage, capture, exécution, rendu).

Organisation
------------
- ``prompt/toolkit/shell.py``        -> ``AssistantShell`` (le REPL)
- ``prompt/toolkit/completer.py``    -> complétion
- ``prompt/toolkit/dialogs.py``      -> boîtes de dialogue
- ``prompt/toolkit/floats.py``       -> panneaux flottants (toolbox, panels)
- ``prompt/toolkit/layout.py``       -> mise en page
- ``prompt/toolkit/styles.py``       -> styles Rich/ptk
- ``prompt/toolkit/toolbox.py``      -> boîte à outils
- ``prompt/toolkit/windows.py``      -> fenêtres
- ``prompt/toolkit/bindings.py``     -> raccourcis clavier

Limites
-------
- Ne PAS implémenter de logique d'infération ici : l'interface **émet** des
  événements, le kernel/agent **consomme** les réponses.
- Voir ``assistant/shell/core/interface/kernel/xonsh/`` pour le côté kernel.
"""
