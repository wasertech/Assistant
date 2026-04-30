"""
Assistant xontrib - Loads Assistant as a proper xonsh xontrib.

Usage::

    $ xontrib load assistant
    $ assistant  # or use natural language in your yonsh session

This xontrib replaces the inner PromptToolkitShell with an AssistantShell,
routing unrecognized commands and syntax errors to the LLM for natural
language interaction.
"""

# Emergency logging - runs before ANY other code
import os as _os

_log = "/tmp/assistant_xontrib.log"


def _debug(msg):
    try:
        with open(_log, "a") as _f:
            _f.write(f"{msg}\n")
    except Exception:
        pass


_debug(f"\n{'=' * 60}")
_debug("Module import STARTED")

import sys as _sys
import traceback as _traceback_mod

_debug("Imports done, entering try block")

# ---------------------------------------------------------------------------
# Module-level error logging — fires even if XSH import crashes xonsh init
# ---------------------------------------------------------------------------
_XONTRIB_LOG = "/tmp/assistant_xontrib_error.log"


def _log_error(msg):
    """Write error message to a persistent log file so it survives shell crashes."""
    try:
        with open(_XONTRIB_LOG, "a") as f:
            f.write(f"\n{'=' * 60}\n{msg}\n{'=' * 60}\n")
    except Exception:
        pass


# Catch any exception during module import and log it before xonsh can swallow it.
try:
    _debug("Importing XSH...")
    from xonsh.built_ins import XSH

    _debug(f"XSH imported: {XSH}")

    _original_xsh_shell = None
    _original_inner_shell = None

    def _is_ready(xsh=None):
        """Check if we're in a proper xonsh session with a shell."""
        if xsh is None:
            xsh = XSH
        if xsh.shell is None or not hasattr(xsh, "execer"):
            return False
        from xonsh.shell import Shell

        if isinstance(xsh.shell, Shell):
            return True
        if callable(getattr(xsh.shell, "prompt", None)):
            return True
        return getattr(xsh.shell, "shell", None) is not None

    _debug("_is_ready defined")

    def _get_inner_shell(xsh=None):
        """Get the inner interactive shell from the outer Shell wrapper."""
        if xsh is None:
            xsh = XSH
        from xonsh.shell import Shell

        if isinstance(xsh.shell, Shell):
            return xsh.shell.shell
        has_shell = getattr(xsh.shell, "shell", None)
        if has_shell is not None and not callable(getattr(xsh.shell, "prompt", None)):
            return has_shell
        return xsh.shell

    _debug("_get_inner_shell defined")

    def _load_xontrib_(xsh=None):
        """Load the Assistant xontrib.

        This function is called by xonsh when you run `xontrib load assistant`.
        It replaces the inner PromptToolkitShell with an AssistantShell, which adds:

        - LLM-powered natural language interaction via _route_to_nlp
        - Custom completers and key bindings
        - Built-in commands (assistant, listen, say, etc.)
        - Environment tweaks for better assistant experience
        """
        if xsh is None:
            xsh = XSH
        try:
            _debug("=== _load_xontrib_ called ===")
            _debug(f"_is_ready check... xsh.shell={xsh.shell}")
            if not _is_ready(xsh):
                print(
                    "Assistant: Cannot load - xonsh shell not initialized. "
                    "Run 'assistant' to start the full shell instead.",
                    file=_sys.stderr,
                )
                return

            _debug("Getting execer...")
            execer = getattr(xsh, "execer", None)
            _debug(f"execer={execer}")

            _debug("Getting inner shell...")
            inner = _get_inner_shell(xsh)
            _debug(f"inner={inner}")

            # Guard: prevent redundant loading if already an AssistantShell
            try:
                from assistant.ptk_shell.shell import AssistantShell as _ASCheck

                if isinstance(inner, _ASCheck):
                    print("Assistant xontrib is already loaded.")
                    return
            except (ImportError, TypeError):
                pass

            _debug("Getting ctx...")
            ctx = getattr(inner, "ctx", {}) if hasattr(inner, "ctx") else {}
            _debug(f"ctx={ctx}")

            _debug("Importing AssistantShell...")
            try:
                from assistant.ptk_shell.shell import AssistantShell
            except ImportError as e:
                print(
                    f"Assistant: Cannot import AssistantShell ({e}). "
                    "Make sure assistant is installed correctly.",
                    file=_sys.stderr,
                )
                return

            _debug("Creating AssistantShell instance...")
            # Create the AssistantShell with same parameters as the original shell
            try:
                new_shell = AssistantShell(execer=execer, ctx=ctx)
                _debug(f"AssistantShell created successfully: {new_shell}")
            except TypeError:
                # Fallback if execer/ctx args differ in this version
                _debug("Got TypeError, trying fallback...")
                try:
                    new_shell = AssistantShell()
                    _debug(f"Fallback AssistantShell created: {new_shell}")
                except BaseException as e2:
                    _log_error(f"Fallback AssistantShell failed: {e2}")
                    print(
                        f"Assistant: Cannot create AssistantShell ({e2}). "
                        "Make sure assistant is installed correctly.",
                        file=_sys.stderr,
                    )
                    return
            except BaseException as e:
                _log_error(f"AssistantShell creation failed: {e}")
                print(
                    f"Assistant: Cannot create AssistantShell ({e}). "
                    "Make sure assistant is installed correctly.",
                    file=_sys.stderr,
                )
                return

            _debug("Replacing inner shell...")
            # Replace only the inner shell (xsh.shell.shell), not xsh.shell itself.
            # This matches how main.py does it:
            #   XSH.shell = Shell(...)          # outer wrapper stays
            #   XSH.shell.shell = AssistantShell(...)  # inner shell replaced
            # xonsh code expects XSH.shell.shell.styler to exist (ptk_shell/__init__.py:518).
            try:
                if hasattr(xsh.shell, "shell"):
                    _original_inner_shell = getattr(xsh.shell, "shell", None)
                    xsh.shell.shell = new_shell
                    _debug("Inner shell replaced successfully")
                else:
                    # No outer wrapper - create a minimal wrapper with .shell attribute
                    from xonsh.shells.ptk_shell import PromptToolkitShell

                    old_shell = xsh.shell
                    _original_xsh_shell = old_shell
                    new_wrapper = PromptToolkitShell(execer=execer, ctx=ctx)
                    new_wrapper.shell = old_shell
                    xsh.shell = new_wrapper
                    # Now replace the inner shell with AssistantShell
                    xsh.shell.shell = new_shell
                    _debug("Wrapper created and inner shell replaced")
            except BaseException as e:
                _log_error(f"Failed to replace inner shell: {e}")
                raise

            _debug("Setting environment variables...")
            env = xsh.env
            env["XONSH_INTERACTIVE"] = True
            env["XONSH_SUBPROC_CMD_RAISE_ERROR"] = False
            env["XONSH_APPEND_NEWLINE"] = False
            env["XONSH_SHOW_COMPLETIONS"] = True
            env["XONSH_AUTOPAIR"] = False
            env["COMPLETIONS_CONFIRM"] = False
            env["XONSH_INTERACTIVE"] = True
            if "Assistant" not in env.get("TITLE", ""):
                env["TITLE"] = "{user} & Assistant in Xonsh @ {hostname}: {cwd}"
            _debug("Environment variables set")

            try:
                _debug("Importing BUILTIN_COMMANDS...")
                from assistant.builtin_cmds import BUILTIN_COMMANDS

                _debug(f"Found {len(BUILTIN_COMMANDS)} builtin commands")

                for name, func in BUILTIN_COMMANDS.items():
                    if name not in xsh.aliases:
                        xsh.aliases[name] = func
                _debug("Builtin commands registered")
            except ImportError as e:
                _debug(f"BUILTIN_COMMANDS import failed: {e}")
                pass

            from xonsh.events import events
            from rich.live import Live
            from rich.markdown import Markdown

            shell_obj = new_shell

            # Check if config exists and run setup wizard if not (like main.py)
            try:
                from assistant.config import get_config

                cfg = get_config()
                if not cfg.exists():
                    from assistant.setup_wizard import get_setup_wizard

                    print("Assistant configuration not found. Running setup wizard...")
                    wizard = get_setup_wizard()
                    if not wizard():
                        print("Setup cancelled or failed. Exiting xontrib load.")
                        return
            except Exception as e:
                _debug(f"Config check/setup failed: {e}")

            intro_text = None
            from rich.console import Console
            from rich.spinner import Spinner as RichSpinner
            from rich.live import Live as RichLive

            intro_chunks = []
            live = None

            def _on_event(event):
                etype = event.get("type", "")
                if etype == "response_stream":
                    chunk = event.get("text", "")
                    intro_chunks.append(chunk)
                    if live is not None:
                        live.update(Markdown("".join(intro_chunks)))

            console = Console()
            spinner = RichSpinner(
                "dots",
                "Model is warming up... (Press [CTRL] + [C] to skip)",
                speed=0.8,
            )

            with RichLive(
                spinner, refresh_per_second=8, transient=False, console=console
            ) as live_ctx:
                live = live_ctx
                try:
                    intro = shell_obj.kernel_interface.get_intro(on_event=_on_event)
                except KeyboardInterrupt:
                    if live is not None:
                        live.stop()
                    try:
                        shell_obj.kernel_interface.agent_client.abort()
                    except Exception:
                        pass
                    intro = None
                except Exception as e:
                    if live is not None:
                        live.stop()
                    shell_obj.log_error(e)
                    intro = shell_obj.kernel_interface.get_random_sorry_sentence()

            # Register on_postcommand handler to route subprocess failures to LLM
            _routed_commands = set()

            @events.on_postcommand
            def _on_postcommand_assistant(cmd="", rtn=0, out=None, ts=None, **kwargs):
                if (
                    hasattr(shell_obj, "kernel_interface")
                    and shell_obj.kernel_interface is not None
                    and rtn != 0
                    and cmd
                    and id(cmd) not in _routed_commands
                ):
                    try:
                        original_cmd = cmd.strip().rstrip("\n")
                        if original_cmd.startswith(
                            "assistant "
                        ) or original_cmd.startswith("assistant\t"):
                            return
                        _routed_commands.add(id(cmd))
                        nlp_error = f"Command returned non-zero exit code {rtn}"
                        if out:
                            nlp_error += f"\nOutput: {out[:200]}"
                        shell_obj._route_to_nlp(
                            original_cmd, XSH.history, error=nlp_error
                        )
                    except Exception as e:
                        _debug(f"_on_postcommand_assistant failed: {e}")

            events.on_post_cmdloop.fire()

            # Apply operator patches after shell is ready
            _inject_nlp_symbols(xsh)
            _patch_execer_for_nlp_operators(xsh)

            _debug("xontrib_load completed successfully")
        except Exception as e:
            # Catch-all to prevent crashing the xonsh shell during loading
            _log_error(
                f"Error loading Assistant xontrib:\n{e}\n\n"
                + "".join(_traceback_mod.format_exception(type(e), e, e.__traceback__))
            )
            print(
                "Assistant: Error loading xontrib. Full traceback written to:\n"
                f"  {_XONTRIB_LOG}",
                file=_sys.stderr,
            )

    _debug("_load_xontrib_ defined")

    # Backward compatibility alias for older xonsh versions
    xontrib_load = _load_xontrib_

    _debug("xontrib_load alias set")

    def xontrib_unload():
        """Unload the Assistant xontrib.

        This function is called by xonsh when you run ``xontrib unload assistant``.
        It restores the original PromptToolkitShell and cleans up aliases.
        """
        if not _is_ready():
            return

        global _original_xsh_shell, _original_inner_shell

        try:
            from xonsh.shells.ptk_shell import PromptToolkitShell
        except ImportError:
            pass
        else:
            inner = _get_inner_shell()
            execer = XSH.execer
            ctx = getattr(inner, "ctx", {}) if hasattr(inner, "ctx") else {}

            # Check if the current shell is an AssistantShell before replacing
            try:
                from assistant.ptk_shell.shell import AssistantShell

                is_assistant_shell = (
                    getattr(inner, "kernel_interface", None) is not None
                )
                if is_assistant_shell:
                    if (
                        _original_xsh_shell is not None
                        and XSH.shell is not _original_xsh_shell
                    ):
                        XSH.shell = _original_xsh_shell
                    elif hasattr(XSH.shell, "shell"):
                        if _original_inner_shell is not None:
                            XSH.shell.shell = _original_inner_shell
                        else:
                            new_shell = PromptToolkitShell(execer=execer, ctx=ctx)
                            XSH.shell.shell = new_shell
            except ImportError:
                pass

        _original_xsh_shell = None
        _original_inner_shell = None

        # Restore environment variables to defaults
        env = XSH.env
        env["XONSH_SUBPROC_CMD_RAISE_ERROR"] = True
        env["XONSH_APPEND_NEWLINE"] = True
        env["XONSH_AUTOPAIR"] = True
        env["COMPLETIONS_CONFIRM"] = True

        if "Assistant" in env.get("TITLE", ""):
            env["TITLE"] = "{user}@{hostname}: {cwd}"

        # Remove built-in command aliases we added
        try:
            from assistant.builtin_cmds import BUILTIN_COMMANDS

            for name in BUILTIN_COMMANDS:
                if name in XSH.aliases:
                    del XSH.aliases[name]
        except ImportError:
            pass

    _debug("xontrib_unload defined")

    def _inject_nlp_symbols(xsh):
        """Inject _assistant_call and Message into xonsh builtins for script access."""
        try:
            from assistant.ptk_shell.operators import (
                _assistant_call,
                Message,
            )

            # Register in builtins so it's available during exec() of scripts
            if hasattr(xsh, "builtins"):
                xsh.builtins._assistant_call = _assistant_call
                xsh.builtins.Message = Message
            else:
                import builtins as _builtins

                _builtins._assistant_call = _assistant_call
                _builtins.Message = Message

        except Exception as e:
            _debug(f"Failed to inject NLP symbols: {e}")

    def _patch_execer_for_nlp_operators(xsh):
        """Patch the execer and register event handlers for ?() and ?[] syntax.

        Uses two strategies:
        1. Register on_transform_command handler (standard xonsh mechanism, covers interactive)
        2. Patch execer.parse() to transform input before lexer (covers script mode)
        """
        try:
            from xonsh.events import events

            @events.on_transform_command
            def _transform_assistant_syntax_nlp(cmd, **kwargs):
                # Skip xonsh builtins that shouldn't be transformed
                cmd_stripped = cmd.strip()
                if cmd_stripped in ("cd", "cd -", "cd +") or cmd_stripped.startswith(
                    "cd "
                ):
                    return cmd
                if cmd and "?" in cmd:
                    from assistant.ptk_shell.operators import transform_assistant_syntax

                    transformed = transform_assistant_syntax(cmd)
                    return transformed
                return cmd

            execer = getattr(xsh, "execer", None)
            if execer is None:
                return

            original_parse = execer.parse

            def parse_with_nlp_transform(input, *args, **kwargs):
                if isinstance(input, str) and "?" in input:
                    from assistant.ptk_shell.operators import transform_assistant_syntax

                    transformed = transform_assistant_syntax(input)
                    if transformed != input:
                        _debug(f"NLP transform parse: {input!r} -> {transformed!r}")
                        return original_parse(transformed, *args, **kwargs)
                return original_parse(input, *args, **kwargs)

            execer.parse = parse_with_nlp_transform

        except Exception as e:
            _debug(f"Failed to patch execer for NLP operators: {e}")

    # Apply patches after shell is ready
    if _is_ready():
        _inject_nlp_symbols(XSH)
        _patch_execer_for_nlp_operators(XSH)

    _debug("Module import COMPLETED successfully")


except Exception as _xontrib_import_err:
    # This catches ANY error during module-level import (including XSH import).
    # xonsh will still crash/fallback, but the traceback is preserved in a file.
    _log_error(
        f"Assistant xontrib FAILED to import at module level:\n{_xontrib_import_err}\n\n"
        + "".join(
            _traceback_mod.format_exception(
                type(_xontrib_import_err),
                _xontrib_import_err,
                _xontrib_import_err.__traceback__,
            )
        )
    )
    print(
        f"\nAssistant xontrib: CRITICAL error during import. "
        f"Full traceback saved to:\n  {_XONTRIB_LOG}\n",
        file=_sys.stderr,
    )
    # Re-raise so xonsh can still do its normal crash/fallback behavior
    raise
