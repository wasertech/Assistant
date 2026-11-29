"""Source code preprocessor for ?() and ?[] NLP operators.

This module provides a source code transformer that converts ?() and ?[] syntax
into _assistant_call() function calls BEFORE xonsh's parser sees the code.

?("query")  -> _assistant_call("query", mode='call')   # Returns Message object
?[ "cmd"]  -> _assistant_call("cmd", mode='route')    # Direct NLP route, displays result

The transformer handles:
- String literals: ?("hello"), ?['world']
- Variable references: ?(x), ?[var]
- Function calls: ?(func()), ?[shell_cmd | grep foo]
- Nested expressions with balanced parentheses/brackets
"""

from typing import Tuple

from assistant.natural_language.message import Message


def _patch_execer_class():
    """Patch Execer.parse at the class level to transform assistant syntax.

    This must be called BEFORE any Execer instances are created (i.e., before
    start_services() in main.py creates the execer). The patch wraps the
    original parse method so that source code containing ?() or ?[] is
    transformed BEFORE xonsh's lexer/tokenizer sees it.

    This is done at the class level so ALL Execer instances (including those
    created by main.py) get the transformation automatically.
    """
    try:
        from xonsh.execer import Execer

        original_parse = Execer.parse

        def parse_with_nlp_transform(self, input, *args, **kwargs):
            if isinstance(input, str) and "?" in input:
                transformed = transform_assistant_syntax(input)
                if transformed != input:
                    return original_parse(self, transformed, *args, **kwargs)
            return original_parse(self, input, *args, **kwargs)

        Execer.parse = parse_with_nlp_transform
    except Exception:
        pass


_patch_execer_class()


def _find_matching_paren(s: str, start: int) -> int:
    """Find the matching closing parenthesis for ?( at position start.

    Args:
        s: The source string
        start: Position of the '?' character

    Returns:
        Index of the closing ')', or -1 if not found
    """
    # Position start should be at '?'
    # Look for '(' immediately after
    depth = 0
    i = start
    length = len(s)

    while i < length:
        if s[i] == "(":
            depth += 1
            if depth == 1:
                # This is the opening paren we want to match
                # Now find the closing one
                i += 1
                depth = 0
                while i < length:
                    if s[i] == "(":
                        depth += 1
                    elif s[i] == ")":
                        if depth == 0:
                            return i
                        depth -= 1
                    i += 1
                return -1
        i += 1

    return -1


def _find_matching_bracket(s: str, start: int) -> int:
    """Find the matching closing bracket for ?[ at position start.

    Args:
        s: The source string
        start: Position of the '?' character

    Returns:
        Index of the closing ']', or -1 if not found
    """
    depth = 0
    i = start
    length = len(s)

    while i < length:
        if s[i] == "[":
            depth += 1
            if depth == 1:
                # This is the opening bracket we want to match
                # Now find the closing one
                i += 1
                depth = 0
                while i < length:
                    if s[i] == "[":
                        depth += 1
                    elif s[i] == "]":
                        if depth == 0:
                            return i
                        depth -= 1
                    i += 1
                return -1
        i += 1

    return -1


def _is_xonsh_expression(content: str) -> bool:
    """Check if content looks like a xonsh expression that should not be auto-quoted.

    Args:
        content: The raw content string from inside ?(...)

    Returns:
        True if content contains xonsh-specific syntax ($var, !cmd, $(), etc.)
    """
    stripped = content.strip()
    # Xonsh variable references
    if "$" in stripped and not stripped.startswith(('"', "'")):
        return True
    # Subprocess/command references
    if "!" in stripped and not stripped.startswith(('"', "'")):
        return True
    # Python expressions with operators, function calls, etc.
    if any(
        op in stripped
        for op in (
            "+",
            "-",
            "*",
            "/",
            "=",
            "==",
            "!=",
            "<",
            ">",
        )
    ):
        return True
    if "(" in stripped or ")" in stripped:
        return True
    if "[" in stripped or "]" in stripped:
        return True
    # List/dict/set comprehensions, generators
    if "{" in stripped and ("}" in stripped):
        return True
    # Multiple tokens separated by spaces that look like Python expressions
    parts = stripped.split()
    if len(parts) > 1 and not stripped.startswith(('"', "'")):
        # Check if it looks like a Python expression (has operators, etc.)
        for part in parts:
            if any(part.startswith(p) for p in ("$", "!", "%", "&", "^", "|", "~")):
                return True
    return False


def _transform_question_call(s: str, pos: int) -> Tuple[str, int]:
    """Transform a ?(...) expression starting at position pos.

    Args:
        s: The source string
        pos: Position of the '?' character

    Returns:
        (transformed_string, new_position) tuple
    """
    # Check that ? is not part of a larger identifier
    if pos > 0 and (s[pos - 1].isalnum() or s[pos - 1] == "_"):
        return s, pos + 1

    # Find the opening parenthesis
    paren_pos = _find_matching_paren(s, pos)
    if paren_pos == -1:
        return s, pos + 1

    # Extract the content inside ?(...)
    content_start = pos + 2  # Skip ?(
    content_end = paren_pos
    content = s[content_start:content_end].strip()

    # Check if content is a simple literal or identifier (no newlines)
    if "\n" in content:
        return s, pos + 1

    # Auto-quote content unless it looks like a xonsh expression or is already quoted
    if not content.startswith(('"', "'")) and not _is_xonsh_expression(content):
        replacement = f"_assistant_call({repr(content)}, mode='call')"
    else:
        replacement = f"_assistant_call({content}, mode='call')"

    # Replace ?(...) with _assistant_call(...)
    result = s[:pos] + replacement + s[paren_pos + 1 :]
    new_pos = pos + len(replacement)

    return result, new_pos


def _transform_question_index(s: str, pos: int) -> Tuple[str, int]:
    """Transform a ?[...] expression starting at position pos.

    Args:
        s: The source string
        pos: Position of the '?' character

    Returns:
        (transformed_string, new_position) tuple
    """
    # Check that ? is not part of a larger identifier
    if pos > 0 and (s[pos - 1].isalnum() or s[pos - 1] == "_"):
        return s, pos + 1

    # Find the opening bracket
    bracket_pos = _find_matching_bracket(s, pos)
    if bracket_pos == -1:
        return s, pos + 1

    # Extract the content inside ?[...]
    # Content is between ?[ and ]
    content_start = pos + 2  # Skip ?[
    content_end = bracket_pos
    content = s[content_start:content_end].strip()

    # Check if content is a simple literal or identifier (no newlines)
    if "\n" in content:
        return s, pos + 1

    # Auto-quote content unless it looks like a xonsh expression or is already quoted
    if not content.startswith(('"', "'")) and not _is_xonsh_expression(content):
        replacement = f"_assistant_call({repr(content)}, mode='route')"
    else:
        replacement = f"_assistant_call({content}, mode='route')"

    # Replace ?[...] with _assistant_call(...)
    result = s[:pos] + replacement + s[bracket_pos + 1 :]
    new_pos = pos + len(replacement)

    return result, new_pos


def transform_assistant_syntax(source: str) -> str:
    """Transform ?() and ?[] syntax in source code.

    This runs BEFORE xonsh's parser, converting custom NLP operators
    into function calls that the assistant provides.

    Args:
        source: Python/xonsh source code string

    Returns:
        Transformed source code with ?() and ?[] replaced by _assistant_call()

    Examples::

        >>> transform_assistant_syntax('?(x)')
        "_assistant_call(x, mode='call')"
        >>> transform_assistant_syntax("result = ?['ls -la']")
        "result = _assistant_call('ls -la', mode='route')"
        >>> transform_assistant_syntax('msg = ?("What time is it?")')
        'msg = _assistant_call("What time is it?", mode="call")'
    """
    result = source
    pos = 0

    while pos < len(result):
        if result[pos] == "?":
            # Check next character
            if pos + 1 < len(result):
                next_ch = result[pos + 1]

                if next_ch == "(":
                    result, new_pos = _transform_question_call(result, pos)
                    pos = new_pos
                    continue
                elif next_ch == "[":
                    result, new_pos = _transform_question_index(result, pos)
                    pos = new_pos
                    continue

        pos += 1

    return result


def transform_and_compile(source: str):
    """Transform assistant syntax and compile to AST (for testing).

    Args:
        source: Source code string

    Returns:
        Compiled AST node or None
    """
    import ast

    transformed = transform_assistant_syntax(source)
    try:
        tree = ast.parse(transformed, mode="exec")
        return tree, transformed
    except SyntaxError as e:
        return None, transformed


def _get_kernel_interface():
    """Get the kernel interface from XSH.shell, looking through wrappers."""
    try:
        from xonsh.built_ins import XSH

        shell = getattr(XSH, "shell", None)
        if shell is None:
            return None

        # Handle outer Shell wrapper -> inner shell
        inner = getattr(shell, "shell", None)
        if inner is not None and callable(getattr(inner, "_route_to_nlp", None)):
            return getattr(inner, "kernel_interface", None)

        # Direct AssistantShell
        if callable(getattr(shell, "_route_to_nlp", None)):
            return getattr(shell, "kernel_interface", None)

        return None
    except Exception:
        return None


def _get_sorry_sentence():
    """Get a random sorry sentence for error handling.

    The sentences live in ``assistant.natural_language.apology``; fall back to a
    static string if that import ever fails.
    """
    try:
        from assistant.natural_language.apology import get_random_apology

        return get_random_apology()
    except Exception:
        return "Sorry, I'm unable to help with that."


def _assistant_call(content: str, mode: str = "call") -> Message:
    """Execute content through the NLP assistant.

    This is the runtime function that ?() and ?[] get transformed into.

    Args:
        content: The string content from inside ?(...) or ?[...]
               Can also be any value (variable, expression result) which is converted to string.
        mode: 'call' returns Message object, 'route' displays result directly

    Returns:
        In 'call' mode: Message object with spoken answer, reasoning tokens, etc.
        In 'route' mode: Result displayed to screen (returns empty Message)
    """
    # Convert to string if needed (handles expressions like ?(1+1) which evaluate to int)
    content = str(content) if not isinstance(content, str) else content

    ki = _get_kernel_interface()

    # If content looks like a variable reference (simple identifier),
    # try to look up its actual value from the shell context
    if (
        content
        and not any(c in content for c in " \t\"'()[]{}")
        and content[0].isalpha()
    ):
        if ki is not None:
            shell = getattr(ki, "_shell", None)
            if shell is not None:
                ctx = getattr(shell, "ctx", {})
                if content in ctx:
                    val = ctx.get(content)
                    if val is not None:
                        content = str(val)

    # If no kernel interface available (script-only mode without AssistantShell), try to create one
    if ki is None:
        try:
            from assistant.natural_language.interface import AssistantInterface

            ki = AssistantInterface()
        except Exception:
            return Message(spoken=_get_sorry_sentence())

    try:
        if mode == "call":
            msg = ki.route_to_nlp(content)
            return msg
        elif mode == "route":
            msg = ki.route_to_nlp(content, display=True)
            return Message()
    except Exception as e:
        return Message(spoken=f"Error: {e}")
