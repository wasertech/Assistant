# Chantier : Traces, Mémoire & Index d'Environnement (Assistant)

> **Branche de travail :** `feat/trace-tool` (base = `dev` @ `e3991e3`, poussée sur GitLab)
> **Document vivant** : on continue de l'éditer au fil des découvertes.
> **Repo consommateur :** OneOS (`feat/trace-editor` sur GitHub) : l'export des traces doit rester compatible avec son pipeline (`request_args.messages`).

## Objectif

Faire d'Assistant une machine à produire des **traces de haute qualité** pour l'ajustement des modèles, en exploitant sa nature de REPL xonsh : **tout est déjà dans la mémoire de l'environnement**. Plus besoin d'un flag booléen (`private_data_gathering_enabled`) pour sauvegarder les traces : on exporte depuis la mémoire, dans plusieurs formats (JSONL OneOS, Arrow, …). En parallèle : donner au modèle un **index des outils disponibles dans l'environnement** (via la complétion xonsh), une **vraie mémoire**, une **compaction intelligente**, des **suggestions utiles** avec un modèle dédié, et un **wizard config** qui permet de choisir un modèle différent par agent et de créer/customiser des agents.

---

## État des lieux (immersion 2026-07-31)

| Élément | Chemin | Constat |
|---|---|---|
| Orchestrator (boucle agent) | `assistant/agent.py` (`Orchestrator`, `Agent`) | Modèle/providers/tools/handoffs **par agent** via config. `chat()` construit le prompt système par tour. |
| Prompt système | `agent.py:474-526` | `instructions + XONSH_INTRO + env_summary + contexte conversation (temps, nb msg) + memory_str` + `dynamic_env` en message système séparé (KV-cache). |
| Env summary | `agent.py:247-342` (`_get_env_summary`) | Scan "HYPER-MINIMAL" de `XSH.ctx` : 20 clés max, 5 vars max. Primitif, pas d'index. |
| Enregistrement traces | `agent.py:1035-1074` (`_log_interaction`) | 1 ligne JSON par appel : `{request_args: {model, messages, temperature, tools}, response: {id, choices, usage, model, created}}`. Pas de session/step/status. |
| Gate d'enregistrement | `agent.py:130-131` | `if self._cfg.private_data_gathering_enabled:` → le **bool**. À supprimer de l'équation traces. |
| **Perte d'info au stockage** | `agent.py:674-691` (`_cleanup_history_for_storage`) | Supprime les `think`, tronque les tool results > 4k chars **avant** écriture. Les traces sont déjà dégradées. |
| Mémoire | `assistant/memory.py` (`SimpleJSONMemory`) | Liste JSON de strings, `search()` = "derniers N éléments". Aucun index réel. |
| **BUG mémoire (silencieux)** | `agent.py:425` | `memory.search()` retourne `{"results": [{"content": m}]}` (memory.py:24) mais `chat()` lit `e['memory']` → `KeyError` avalé par `except: pass` → **la recherche mémoire ne marche jamais dans le chat**. |
| **BUG idem (builtin)** | `builtin_cmds.py:394` | `memory search` lit `entry.get("memory", "")` → affiche toujours vide. |
| Outils mémoire | `tools.py:480-504` (`execute_memory_search/add`) | OK côté shape (`e['content']`), mais **désactivés par défaut** : commentés dans `DEFAULT_CONFIG` (orchestrator) et absents de la checkbox du wizard (`setup_wizard.py:598-605`). |
| Compaction | `agent.py:1076-1125` (`_compact_context`) | Sliding window naïf : drop du milieu, remplacé par un message système avec les 100 premiers chars de chaque message. **Très faible.** `use_summarization` existe en config mais n'est pas utilisé. |
| Complétion | `assistant/ptk_shell/completer.py` | Agent `completer` dédié possible (config) : prédiction LLM via `/completions`, cache+debounce. Déjà séparé de l'orchestrateur ✅. |
| Wizard config | `assistant/setup_wizard.py` (1110 l.) | `run_initial_setup` / `run_setup_wizard` / `manage_agents` / `create_agent` / `edit_agent`. Existe ✅ mais à enrichir (modèles par agent, agents custom, mémoire, completer). |
| Commandes built-in | `assistant/builtin_cmds.py` (`BUILTIN_COMMANDS`) | `echo, pwd, assistant, listen, say, memory, config, help, reset`. La nouvelle commande `traces` s'ajoute ici. |
| Xonsh dispo | venv : **xonsh 0.23.2** | `CommandsCache(env).all_commands()` (index des binaires du PATH), 16 modules `xonsh.completers` (commands, path, python, dirs, man, environment, …). **Matière première de l'index.** |
| Historique xonsh | `XSH.history` (JSON history) | Enregistre chaque entrée shell : la "mémoire de l'environnement" extensible. |

### Bugs & dette à corriger (prérequis Phase 0)

- [ ] `agent.py:425` : `e['memory']` → `e['content']` (le KeyError silencieux masque tout).
- [ ] `builtin_cmds.py:394` : `entry.get("memory")` → `entry.get("content")`.
- [ ] Réactiver `memory_search`/`memory_add` dans `DEFAULT_CONFIG` (orchestrator) et dans `create_agent` (checkbox).
- [ ] `_cleanup_history_for_storage` : ne plus supprimer les `think` ; conserver les tool results complets dans la trace (tronquer seulement à l'affichage, pas au stockage).
- [ ] `use_summarization` config existante mais jamais branchée.

---

## Vision : distinction **méthode d'exécution** (xonsh / subproc / nlp)

Chaque étape d'une trace doit enregistrer **comment** elle a été exécutée :

| Méthode | Définition | Où la détecter |
|---|---|---|
| `xonsh` | Code exécuté dans le REPL partagé (état persistant : vars, imports, cwd) | `execute_xonsh` quand le code passe par l'execer xonsh |
| `subproc` | Exécution en sous-processus isolé (pas de persistance d'état) | `subprocess.run`, `os.system`, `!(...)`/`$()` capturés, ou `capture=False` |
| `nlp` | Routé vers le LLM, pas d'exécution shell (question, handoff) | Routing du shell (`assistant_fn`), `transfer_to_*` |
| `tool` | Autres outils (web_search, read_file, memory…) | `_process_tool_calls` par `fn_name` |

**Implémentation :** un classifieur `classify_execution(code, capture)` dans `assistant/traces/schema.py` (heuristique sur le code + surcharge explicite), et l'instrumentation au point d'exécution (`agent.py:_process_tool_calls`, routing shell). Le champ `execution` est stocké dans chaque `Step` et exporté.

### Modèles par usage : décision utilisateur au wizard

Le wizard demande à l'utilisateur quel modèle utiliser pour **chaque rôle**. L'idée : en interactif on veut un MoE rapide et efficient ; quand on génère des traces on peut se permettre un modèle beaucoup plus grand (et lent) ; la prédiction veut un petit modèle à faible latence.

| Usage | Rôle dans la config | Type recommandé | Exemple local |
|---|---|---|---|
| Chat interactif | `agent.orchestrator.model` | MoE rapide et efficient | qwen3.6-27b-mtp (26 tps) |
| Génération / régénération de traces | `traces.model` (nouveau) | Grand modèle (dense / raisonnement) | grm dense Q5, DeepSeek V4 |
| Prédiction / complétion | `agent.completer.model` | Petit, latence faible | ornith |
| Mémoire / embeddings | `memory.embed_model` (placeholder existant, config.py:206) | Léger local | gemma-4-26b-a4b |

C'est **l'utilisateur** qui décide : le wizard pose la question pour chaque rôle, avec des defaults proposés mais modifiables (Phase 7).

> **Décision structurelle (Phase 7, implémentée)** : le rôle traces s'écrit dans
> `traces.model` (section top-level sœur de `traces.enabled`), **pas**
> `agent.traces.model`. Raison : `agent.py:196-200` instancie un `Agent` pour
> chaque entrée de `cfg.raw["agent"]` — un agent fantôme `traces` serait construit
> comme vrai agent, listé dans `manage_agents`, proposé dans les checkboxes
> handoffs et polluerait `self.agents`. `memory.embed_model` existait déjà comme
> placeholder (config.py:206) ; le wizard le pose (config-only, aucun embedding
> généré aujourd'hui).

---

## Architecture cible

```
assistant/traces/                 # NOUVEAU sous-module (la "commande dédiée")
├── __init__.py
├── schema.py                     # Trace, Step (avec .execution), status, edits[]
├── store.py                      # SQLite (~/.assistant/assistant.db, sqlite3 stdlib + FTS5) : traces/steps, migration conv_*.jsonl
├── export.py                     # exporters : oneos-jsonl (request_args.messages), arrow (pyarrow), sft
└── cmd.py                        # commande built-in `traces` (list/show/edit/regen/eval/validate/refuse/export)

assistant/envindex.py             # NOUVEAU : index des helpers via complétion xonsh
assistant/projectfile.py          # NOUVEAU : mémoire de dossier (.Assistant.toml libre, tomllib)
assistant/compress.py             # NOUVEAU : couches de densité (caveman think, rtk-like tool output, skeleton ancien, résumé rolling)
assistant/memory.py               # AMÉLIORÉ : vrai index (keyword + embeddings légers) + scopes global/project
assistant/agent.py                # MODIFIÉ : instrumentation steps, compaction LLM, injection index
assistant/tools.py                # MODIFIÉ : cmd_search + outils mémoire v2
assistant/builtin_cmds.py         # MODIFIÉ : enregistrement de `traces`
assistant/setup_wizard.py         # MODIFIÉ : modèles par agent, agents custom, completer, mémoire
```

**Schéma de step (trace.v2)** : rétrocompatible avec OneOS à l'export :

```json
{
  "schema": "trace.v2",
  "conversation_id": "conv_20260731_184501_ab12",
  "step": 3,
  "created_at": "2026-07-31T18:45:01+02:00",
  "model": "qwen3.5:35b-a3b",
  "execution": "xonsh",
  "status": "pending",
  "user_msg": {"content": "…"},
  "assistant": {
    "content": "…",
    "reasoning": "…",
    "tool_calls": [{"id": "call_1", "name": "xonsh", "arguments": "…"}]
  },
  "tool_results": [{"call_id": "call_1", "exit_code": 0, "stdout": "…", "stderr": "", "error": null}],
  "tokens": {"prompt": 123, "completion": 45},
  "edits": []
}
```

### Mémoire de dossier : `.Assistant.toml` (libre, unifiée avec la mémoire)

**Free-form, décidé par l'agent** : pas de schéma imposé. Le fichier est une **forme de mémoire** : la mémoire globale (`~/.assistant/memory.json`) pour les faits transverses, `.Assistant.toml` pour la mémoire du dossier courant. Tous les dossiers n'en ont pas besoin ; quand il existe, son contenu dépend du projet (notes, décisions, commandes utiles, conventions, état du chantier…). L'agent décide de la structure à la volée.

```toml
# Exemple libre : ce que l'agent juge utile pour CE dossier
[notes]
chantier = "traces/mémoire, branche feat/trace-tool"
conventions = ["commit+push sur feat/trace-tool après chaque doc"]

[decisions]
"modèles par rôle" = "wizard: interactif MoE rapide, traces gros modèle"
```

**Unification avec la mémoire** (le point clé) :
1. `memory.py` gagne la notion de **scope** : `global` (store existant) et `project` (`.Assistant.toml` du cwd). Mêmes outils, deux stores : `memory_search`/`memory_add`/builtin `memory` avec `--scope project` (ou auto si le dossier a un fichier).
2. `memory_str` du prompt fusionne : mémoire globale + mémoire du dossier courant (si fichier présent).
3. Création **seulement quand l'agent en a besoin** (pas auto partout) : la prompt explique le principe, comment parser/écrire (`tomllib`, libre), et qu'il faut le créer s'il est utile et absent.
4. Ancrage prompt : `XONSH_INTRO` (`assistant/nlp/xonsh.py`) + section mémoire du prompt système.
5. La famille `.Assistant.*` reste ouverte (ex. `.Assistant.traces.jsonl` pour les traces du dossier), mais le contexte/mémoire de dossier = ce fichier libre.

---

## Phases

### Phase 0 : Fondations (fix mémoire + tests)
1. Fix `agent.py:425` et `builtin_cmds.py:394` (`e['content']`).
2. Réactiver les outils mémoire par défaut + checkbox wizard.
3. Ne plus supprimer les `think` dans `_cleanup_history_for_storage` (les conserver dans la trace ; tronquer à l'affichage).
4. Tests : `tests/test_memory.py` (search/add roundtrip), `tests/test_trace_storage.py`.
5. Commit sur `feat/trace-tool`.

### Hotfix Phase 0 : borne douce rtk-like (recommandation review)
1. `assistant/compress.py` : `compress_tool_output` (déterministe, command-aware) : JSON → résumé structurel (nb items + premier item), commandes tail-heavy (`git`, `ls`, `find`…) → head court + tail large, générique → head + tail équilibré, marqueur du nb de chars drop.
2. Config : `context.max_tool_output_in_context` (défaut 20000), distinct de `max_command_output_length` (affichage).
3. `_process_tool_calls` : si le tool result dépasse la borne, il est compressé **pour le contexte** ; la version complète est conservée sur `_full_output` et **restaurée par `_log_interaction`** (fidélité trace, stockage intact).
4. `compress_tool_output` est **sorti de la Phase 5** : il existe maintenant, la Phase 5 le complète (couche 1 de l'échelle de densité).
5. Tests : `tests/test_compress.py` (sous la borne, JSON, tail-heavy, générique) + régressions source dans `test_trace_storage.py`.

### Phase 1 : Sous-module `traces` + commande built-in (FAIT)
1. `schema.py` : dataclasses `Conversation`/`Step`, enum `Execution` (xonsh/subproc/nlp/tool), `status`, `edits[]`, classifieur. **Déviation documentée** : `user_msg` = dernier message user du run_messages (pour un tour tool_call, c'est l'utilisateur original, acceptable Phase 1, affiner Phase 2) ; `tool_results` = messages tool du tour, clés privées nettoyées ; `messages` = run_messages **pré-compaction** (fidélité : la compression n'agit que sur le prompt).
2. `store.py` : **SQLite** (`~/.assistant/assistant.db`, `sqlite3` stdlib + FTS5) : tables `conversations`/`steps`, index natifs (status, model, date) ; **exposé dans le prompt système** : tableau compressé des conversations précédentes (id, date, modèle, statut, n_steps, sujet). **Migration des `conv_*.jsonl` existants : non implémentée (décalée)** : l'import one-shot restera un script manuel tant que le besoin n'est pas réel. Thread-safety : TOUTES les méthodes publiques prennent le lock (les lectures non verrouillées corrompaient la connexion partagée, `InterfaceError`/`JSONDecodeError`).
3. `cmd.py` : `traces list [--status X] [--model Y]`, `traces show <id> [--step N]` (un tour par écran), `traces regen <id> <step> [--model <id>]`.
4. Enregistrer `traces` dans `BUILTIN_COMMANDS`. FAIT.
5. Instrumentation : `_record_step` remplace `_log_interaction` (v1 JSONL supprimé), câblé dans `chat()` à chaque API call (3 points : tool_calls, handoff, réponse simple). **Gate = `traces.enabled` (défaut true, opt-out explicite)** : le gate `private_data_gathering_enabled` est retiré (c'était Phase 2, mais `traces.enabled` préserve le contrôle produit). Mode dégradé : si la DB échoue à l'init, `_traces_ok=False` court-circuite `_record_step` (pas d'échec FK silencieux par étape). Restauration `_full_output` conservée (hotfix Phase 0), appliquée aussi à `tool_results`.
6. `traces regen <id> <step> [--model <id>]` : régénère une étape via le client LLM existant (`provider.create_client`), l'ancienne version reste dans `edits[]`. `--model` inconnu → **`ValueError` clair** (plus de silence : l'utilisateur croyait utiliser un gros modèle). **Le rôle traces du wizard est planifié Phase 7** : en attendant, `--model` accepte tout id de `DEFAULT_MODELS_BY_PROVIDER` / config `model.<id>`, défaut = modèle de l'étape.
7. Tests + commit. FAIT : `tests/test_traces_phase1.py` (schéma, store, record_step, cmd, env summary), régressions source mises à jour, suite complète verte.

### Phase 2 : Export depuis la mémoire (FAIT)
1. `history.py` réécrit : **pont XSH.history** = struct de history canonique. `append_step(step)` miroire chaque step dans `XSH.history` (entrée `inp`/`out`/`rtn`/`ts` + `meta` step), appelé depuis `_record_step` (best-effort, jamais bloquant). `steps_from_history()` reconstruit des steps depuis les fichiers JSON xonsh (primitif de reconstruction).
2. `export.py` : `traces export <id|--all> --format oneos` (reconstruit `request_args.messages` exact, snapshot pré-call, enveloppe `response` restreinte) ; `--format arrow` (pyarrow) ; `--format sft` (conversation complète : fin toujours sur message agent, `reasoning`/réflexion après chaque user et chaque tool result, champ dédié `completion` = cible d'entraînement explicite).
3. Validation croisée : **invariants recalés sur la réalité** (68 fichiers legacy réels, 100 % finissent sur `user`/`tool`, jamais `assistant`) : (a) pas de tool-call msg avec content non vide, (b) chaque **tool result non terminal** suivi d'une réponse assistant, (c) le tableau se termine sur le dernier input (user ou tool), la complétion vit dans l'enveloppe `response.choices[0].message`. Le classifieur legacy (`extract_traces`) garde sa logique, le gap (fichiers à last_role=user vs tool) est reporté en Phase 3.
4. Tests + commit (review `phase2.md` traitée : `--all` skip les conv vides, `--output`+`--all` → erreur explicite, `normalize_messages` → `ValueError`, `_epoch_from_iso` → `None` au lieu de 0).

### Phase 3 : Index d'environnement (`cmd_search` + injection) (FAIT)
1. `envindex.py` : collecte **lazy** (après input utilisateur, jamais au démarrage) des helpers :
   - `os.scandir` + `os.access(X_OK)` sur le PATH (pas de dépendance xonsh à l'import),
   - modules `xonsh.completers` (commands, path, python, dirs, man, environment…) → suggestions typées,
   - fonctions/vars définies dans `XSH.ctx` (déjà scannées par `_get_env_summary`).
2. Index rapide : nom → {description courte, catégorie, doc/help disponible (`obj?`, `$man`)}.
3. Outil `cmd_search` dans `tools.py` : le modèle cherche les outils résolus depuis le PATH au lieu de deviner.
4. Injection intelligente : **les 5 meilleures commandes pertinentes pour la requête courante** ajoutées au bloc dynamique de `_get_env_summary` (pas littéralement aux tools du modèle : le pattern KV-cache friendly prime, déviation assumée vs plan item 4).
5. Branché sur `_get_env_summary` (remplace le scan minimal) + tests + commit.
6. `memory.py` : notion de **scope** (`global` + `project`) ; le scope project lit/écrit `.Assistant.toml` du cwd (libre, `tomllib`).
7. `projectfile.py` : helpers lecture/écriture du `.Assistant.toml` (free-form), **créé seulement si l'agent en a besoin**.
8. `memory_str` : fusion mémoire globale + mémoire du dossier courant.
9. **Intégration prompt** (`XONSH_INTRO`) : expliquer que c'est une mémoire de dossier, libre, à créer s'il est utile et absent. (Fix review : `memories` = **array de strings**, jamais `[[memories]]`.)
10. Tests + commit.
**Review `phase3.md` traitée** : (Bug 1) `memory add` single message stocké verbatim sans préfixe `role:` (shell et tool LLM identiques) ; (Bug 2) doc XONSH_INTRO alignée sur le schéma réel `memories = [...]` + test round-trip tomllib ; (Bug 13) `tomli_w` manquant → erreur remontée (plus de silence) ; (S7) TTL et budget statique configurables via `context.env_summary_ttl` / `env_summary_static_budget` ; (S5) guard `memory_enabled` dupliqué retiré ; (S11) `memory add` affiche le total ; (S12) TODO atomic write Phase 4 ; (S4/S9) budget `render_entries` documenté + tests overshoot.

### Phase 4 : Mémoire v2 (FAIT)
1. `memory.py` : index réel dans la **même DB SQLite** : table `memory` (id, scope, content, source, timestamp, status, embedding BLOB) + **FTS5** pour la recherche mots-clés, embeddings optionnels (modèle léger local), cap intelligent au lieu de "100 derniers".
   - **RDV dûres assumées (review)** : le cap intelligent reste à l'application et pas à l'insertion — `memory_add` ne force pas de plafond (la DB croît), le cap (`max_entries`, défaut 100) s'applique à la **lecture** (`memory_get_all`/`rows`) ; `memory count` affiche le total réel non-purger. `memory_embed_model` est un **placeholder Phase 7** déclaré (colonne `embedding` jamais remplie aujourd'hui ; `embed_model` par défaut `None` dans DEFAULT_CONFIG).
2. Outils `memory_search`/`memory_add` enrichis (limite, filtres, suppression par id).
   - **Review M1** : le champ `status` du spec `memory_search` retiré (il mentait au modèle : lu puis ignoré — pas de statut `archived` réel).
   - **Review M2** : `memory_delete` restreint à `scope='global'` (spec enum + garde exécuteur) ; projet n'a pas de rowid stable.
3. Intégration prompt : `memory_str` construit avec les vrais résultats + phrase d'explication de l'interaction mémoire (outils dédiés + accès direct via `xonsh`).
4. **Review C2/C3** : la façade `rows()` expose le `rowid` SQLite et est ordonnée plus-récent-premier ; `memory list` affiche `#id` et le total réel (`count()`), `memory search` affiche l'id quand dispo. `memory delete` devient utilisable.
5. Tests + commit. **Review traitée** : C1 (patch `ASSISTANT_PATH` du test de migration), C2 (tri + `memory list`), C3 (rowids exposés), M1 (status retiré), M2 (delete global only), M3 (`@property` + clé `embed_model`), M4 (`or 100` retiré : `max_entries=0` = pas de cap), M5 (doc FTS mot-entier vs substring). `black`, suite complète verte (519 passed).

### Phase 5 : Compression adaptée à Assistant (couches de densité)

**Principe** : pas de résumé global du milieu, mais une **échelle de densité par couches** selon l'âge des messages (techniques inspirées de `caveman-compression` et `rtk` (Rust Token Killer), **sans en dépendre**) :

| Couche | Âge | Traitement | Technique |
|---|---|---|---|
| 0 | Derniers N rounds | **Pleine précision** (intacts, friendly KV-cache) | aucun |
| 1 | Rounds moyens | Pensées → **caveman** ; sorties d'outils → **rtk-like** | LLM dédié léger (`context.summ_model`, jamais l'orchestrateur) + règles déterministes command-aware |
| 2 | Rounds les plus anciens | **Drop raisonnement + sorties d'outils** ; garder l'intention utilisateur + conclusion/action de l'assistant + faits clés extraits | `compress_skeleton` (déterministe, fallback LLM dédié) |
| 3 | Dernier recours (si le budget contexte est encore dépassé) | **Résumé LLM dédié des tours les plus anciens → rolling window** : résumé incrémental au fil des tours qui vieillissent | `summarize_oldest` (merge incrémental, jamais l'orchestrateur) |

1. `compress.py` : compléter les compresseurs (le rtk-like `compress_tool_output` existe déjà depuis le hotfix Phase 0) : `compress_think` (caveman via LLM dédié, fallback heuristique), `compress_skeleton` (couche 2 : drop think + tool outputs, garde intention utilisateur, conclusion/action assistant, faits clés promus en une ligne), `summarize_oldest` (couche 3 : résumé rolling des tours les plus anciens, merge incrémental, jamais l'orchestrateur).
2. Intégré dans `_compact_context` : échelle 0 → 1 → 2 → 3, **seuils configurables** (`context.compaction_layers` : N rounds pleine précision, M rounds compressés, P rounds squelette, le reste en résumé rolling) ; la couche 3 ne se déclenche que si le budget est encore dépassé après la couche 2. La couche 3 est rendue **dans le prompt système** (bloc résumé rolling, pattern `dynamic_env` : fin de message système, KV-cache friendly), pas comme message de conversation.
3. Garder le fallback fenêtré si la compression échoue/timeout.
4. `use_summarization` branché sur la config existante.
5. Cohérence traces : la compression n'agit que sur le **prompt**, le stockage garde tout (v2, voir Phase 0/1) : complète `TODO(traces)` sur `_cleanup_history_for_storage`.
6. Note : le modèle peut déjà raisonner en format caveman (trick de prompt), la compression s'applique ensuite aux pensées passées.
7. Tests (compaction sur trace longue : tokens avant/après par couche, faits conservés, conclusions de la couche 2 exploitables) + commit.

### Phase 6 : Suggestions & prédiction
1. Les suggestions xonsh (completion) guident le modèle : injecter dans le prompt les complétions du contexte courant (`completer.py` → `envindex`).
2. S'assurer que la prédiction n'utilise **jamais** le modèle de l'orchestrateur : l'agent `completer` existe déjà (config), l'exposer dans le wizard (Phase 7).
3. Rendre les suggestions plus utiles : filtrer par type (commande/fichier/var), scorer par fréquence d'usage.
4. Tests + commit.

### Phase 7 : Wizard config enrichi (FAIT)
1. `manage_agents` : modèle exposé plus lisible (`Edit: <id> (<model>|default)` et
   `Edit Model (<model>)` dans `edit_agent`).
2. `create_agent` : checkbox outils **complète** dérivée de `TOOL_REGISTRY`
   (`_agent_tool_choices`, inclut `cmd_search` absent avant) ; **modèle
   optionnel** (défaut = modèle de l'orchestrator — plus d'obligation de créer un
   modèle pour créer un agent).
3. Écran **« Models by Usage »** (`manage_role_models`, entrée du menu principal
   entre Agent Management et Web Search) : un modèle par rôle — interactif
   (`agent.orchestrator.model`), traces (`traces.model`), prédiction
   (`agent.completer.model`, warning provider latence), mémoire
   (`memory.embed_model`, placeholder config-only).
4. `traces regen` : cascade `_resolve_regen_model` — `--model` explicite >
   `traces.model` configuré > modèle d'origine du step ; rôle traces configuré
   mais invalide → `ValueError` clair (pas de fallback silencieux).
5. `run_initial_setup` (premier lancement) : prompt « Assign different models per
   role? » après le choix du modèle par défaut (traces/prediction/memory ;
   interactif reste le défaut choisi). Fix préexistant : `DEFAULT_CONFIG.copy()`
   → `copy.deepcopy` (les mutations `traces.model`, `memory.embed_model` et
   `model = "default"` ne corrompent plus la constante module).
6. Warning provider Ollama/LM Studio factorisé dans `_warn_if_latency_provider`
   (partagé par `manage_completion`, rôle prédiction, initial setup).
7. Tests (`traces_model` property, cascade `_resolve_regen_model`,
   `_agent_tool_choices`) + vérification interactive via `config` + commit.

---

## Dépendances nouvelles
- `pyarrow` (export Arrow) : optionnel, import lazy dans `export.py`.
- Aucune dépendance pour l'index (xonsh 0.23.2 fournit tout).

## Risques & questions ouvertes
- **Compat OneOS** : l'export `request_args.messages` doit rester identique au format actuel (contrat avec `edit_traces.py`/`extract_traces.py`). Ne pas changer la structure des messages, seulement ajouter du métadonnée.
- **Perf** : `CommandsCache.all_commands()` peut être lent au premier appel : collecte lazy + cache TTL.
- **KV-cache** : l'injection dynamique d'outils change le prompt système : à faire en fin de message système (déjà le pattern `dynamic_env`), jamais en tête.
- **Embeddings mémoire** : modèle choisi par l'utilisateur au wizard (rôle mémoire) ; default proposé gemma/ornith sur llama-server :8080.
- **Arrow** : le consommateur OneOS ne lit que du JSONL aujourd'hui : l'export Arrow est un format de sortie libre (dataset HF), pas une entrée pipeline.
- ~~Faut-il un `traces regen`…~~ → **Oui**, intégré Phase 1 item 6 : `--model` pour le gros modèle de traces, ancienne version conservée dans `edits[]`.

## À faire ailleurs (OneOS)
- Améliorer substantiellement `edit_traces.py` (wizard de curation) pour consommer les traces v2 et produire le set d'ajustement : suivre sur `feat/trace-editor` (OneOS), document séparé.
