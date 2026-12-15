import subprocess
import sys
import json
import re
import time
import ast
import difflib
import hashlib
import os
import tempfile
from pathlib import Path


def get_base_dir():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent

BASE_DIR           = get_base_dir()
API_CONFIG_PATH    = BASE_DIR / "config" / "api_keys.json"
DESKTOP            = Path.home() / "Desktop"
MAX_BUILD_ATTEMPTS = 3
# Model choice lives in core/gemini.py, and so does the timeout and the
# fallback ladder. Writing a model name here is what left this file hanging
# forever whenever that one alias was unwell.
from core import gemini


def _get_api_key() -> str:
    with open(API_CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)["gemini_api_key"]


def _get_gemini(tier: str = gemini.SMART):
    """Writing and fixing code is the reasoning tier; a 60s deadline because a
    whole file can come back."""
    class _W:
        def generate_content(self, contents):
            resp = gemini.call(contents, tier=tier, timeout_ms=60000)
            if resp is None:
                raise RuntimeError("every Gemini model on the ladder failed")
            return resp

    return _W()


def _clean_code(text: str) -> str:
    text = text.strip()
    text = re.sub(r"^```[a-zA-Z]*\n?", "", text)
    text = re.sub(r"\n?```$", "", text)
    return text.strip()


def _resolve_save_path(output_path: str, language: str) -> Path:
    ext_map = {
        "python": ".py", "py": ".py",
        "javascript": ".js", "js": ".js",
        "typescript": ".ts", "ts": ".ts",
        "html": ".html", "css": ".css",
        "java": ".java", "cpp": ".cpp", "c": ".c",
        "bash": ".sh", "shell": ".sh", "powershell": ".ps1",
        "sql": ".sql", "json": ".json", "rust": ".rs", "go": ".go",
    }
    if output_path:
        p = Path(output_path)
        return p if p.is_absolute() else DESKTOP / p
    ext = ext_map.get((language or "python").lower(), ".py")
    return DESKTOP / f"jarvis_code{ext}"


def _read_file(file_path: str) -> tuple[str, str]:
    if not file_path:
        return "", "No file path provided."
    p = Path(file_path)
    if not p.exists():
        return "", f"File not found: {file_path}"
    try:
        return p.read_text(encoding="utf-8"), ""
    except Exception as e:
        return "", f"Could not read file: {e}"


def _save_jarvis_source_with_confirmation(
    path: Path,
    content: str,
    change_description: str = "",
) -> str | None:
    """Protect edits to this running project's own Python source.

    External files keep the normal code-helper behaviour. Files inside the
    Jarvis installation are restricted to known source folders, syntax-checked,
    backed up outside the repository, and written only after a human confirms
    the proposed diff in the HUD.
    """
    try:
        if path.is_symlink():
            return "Refused: symbolic links cannot be modified by the self-code editor."

        absolute_path = Path(os.path.abspath(path))
        try:
            absolute_path.relative_to(BASE_DIR.resolve())
        except ValueError:
            return None  # Not part of this Jarvis installation.

        resolved = path.resolve()
        try:
            relative = resolved.relative_to(BASE_DIR.resolve())
        except ValueError:
            return "Refused: this project path resolves outside the Jarvis folder."

        # Only existing Python source files in the application source tree.
        allowed_root_file = len(relative.parts) == 1 and relative.name in {"main.py", "ui.py"}
        allowed_source_dir = (
            len(relative.parts) >= 2
            and relative.parts[0] in {"actions", "core", "memory", "plugins"}
            and relative.suffix == ".py"
        )
        if relative.suffix != ".py" or not (allowed_root_file or allowed_source_dir):
            return (
                f"Refused: {relative.as_posix()} is not an allowed Jarvis Python source file. "
                "Only main.py, ui.py, and Python files under actions/, core/, memory/, or plugins/ can be edited."
            )
        if relative.as_posix() == "actions/code_helper.py":
            return "Refused: the self-edit safety and approval mechanism cannot edit its own guard file."
        if not resolved.is_file():
            return "Refused: self-modification can edit existing files only; it cannot create or delete project files."
        if len(content) > 350_000:
            return "Refused: the proposed source file is too large for a safe single-file edit."

        original_bytes = resolved.read_bytes()
        original_text = original_bytes.decode("utf-8")
        if original_text == content:
            return f"No changes were needed for {relative.as_posix()}."

        # Parse only; never execute the proposed code during validation.
        ast.parse(content, filename=str(resolved))
        original_hash = hashlib.sha256(original_bytes).hexdigest()

        stamp = str(time.time_ns())
        backup_path = (
            Path.home() / ".jarvis_backups" / "jarvis-opensource"
            / relative.parent / f"{relative.name}.{stamp}.bak"
        )
        diff_lines = list(difflib.unified_diff(
            original_text.splitlines(),
            content.splitlines(),
            fromfile=f"{relative.as_posix()} (current)",
            tofile=f"{relative.as_posix()} (proposed)",
            lineterm="",
        ))
        preview = "\n".join(diff_lines[:24])
        if len(diff_lines) > 24:
            preview += "\n... diff preview shortened; the full original is backed up."
        summary = (change_description or "Code update requested by the user").strip()
        title = f"Approve Jarvis code change: {relative.as_posix()}"
        detail = (
            f"File: {relative.as_posix()}\n"
            f"Requested change: {summary[:350]}\n"
            f"Validation: Python syntax passed (ast.parse); code was not executed.\n"
            f"Backup after approval: {backup_path}\n\n"
            f"Diff preview:\n{preview[:2200]}"
        )

        from core import confirm as confirm_gate
        if confirm_gate.pending_title():
            return (
                "Another confirmation is already waiting on the HUD. "
                "Please approve or cancel it before proposing another code change."
            )

        def _apply_confirmed_change() -> str:
            temp_name = None
            try:
                current_bytes = resolved.read_bytes()
                current_hash = hashlib.sha256(current_bytes).hexdigest()
                if current_hash != original_hash:
                    return (
                        f"Refused to overwrite {relative.as_posix()}: the file changed "
                        "after the proposal was prepared. Please ask me to prepare it again."
                    )

                current_text = current_bytes.decode("utf-8")
                ast.parse(content, filename=str(resolved))
                backup_path.parent.mkdir(parents=True, exist_ok=True)
                backup_path.write_bytes(current_bytes)

                with tempfile.NamedTemporaryFile(
                    mode="w",
                    encoding="utf-8",
                    newline="",
                    prefix=f".{resolved.name}.",
                    suffix=".tmp",
                    dir=str(resolved.parent),
                    delete=False,
                ) as temp_file:
                    temp_file.write(content)
                    temp_file.flush()
                    os.fsync(temp_file.fileno())
                    temp_name = temp_file.name

                os.replace(temp_name, resolved)
                temp_name = None
                return (
                    f"Updated {relative.as_posix()} after your confirmation. "
                    f"Original backup: {backup_path}. "
                    "Restart Jarvis to load the changed code. No automatic execution was performed."
                )
            except Exception as exc:
                return f"Could not apply the confirmed change to {relative.as_posix()}: {exc}"
            finally:
                if temp_name:
                    try:
                        os.unlink(temp_name)
                    except OSError:
                        pass

        return confirm_gate.request(
            key="jarvis_self_code",
            title=title,
            detail=detail,
            run=_apply_confirmed_change,
        )
    except SyntaxError as exc:
        return (
            f"Refused: the proposed Python code has a syntax error at line "
            f"{exc.lineno}: {exc.msg}. The original file was not changed."
        )
    except UnicodeDecodeError:
        return "Refused: the existing source file is not valid UTF-8."
    except Exception as exc:
        return f"Could not prepare a safe self-code change: {exc}"


def _save_file(path: Path, content: str, change_description: str = "") -> str:
    try:
        guarded_result = _save_jarvis_source_with_confirmation(
            path, content, change_description
        )
        if guarded_result is not None:
            return guarded_result

        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return f"Saved to: {path}"
    except Exception as e:
        return f"Could not save: {e}"


def _preview(code: str, lines: int = 10) -> str:
    all_lines = code.splitlines()
    preview   = "\n".join(all_lines[:lines])
    suffix    = f"\n... ({len(all_lines) - lines} more lines)" if len(all_lines) > lines else ""
    return preview + suffix


def _has_error(output: str) -> bool:
    error_signals = ["error", "exception", "traceback", "syntaxerror",
                     "nameerror", "typeerror", "stderr", "failed", "crash"]
    return any(s in output.lower() for s in error_signals)


def _take_screenshot() -> Path | None:
    try:
        import pyautogui
        screenshot_path = Path.home() / "Desktop" / f"jarvis_debug_{int(time.time())}.png"
        screenshot = pyautogui.screenshot()
        screenshot.save(str(screenshot_path))
        print(f"[Code] 📸 Screenshot: {screenshot_path}")
        return screenshot_path
    except Exception as e:
        print(f"[Code] ⚠️ Screenshot failed: {e}")
        return None


def _image_to_base64(path: Path) -> str:
    import base64
    return base64.b64encode(path.read_bytes()).decode("utf-8")


_VALID_INTENTS = {"write", "edit", "explain", "run", "build", "screen_debug", "optimize"}


def _detect_intent(description: str, file_path: str, code: str) -> str:
    """
    Language-independent intent detection — NO fixed keyword list.
    Whatever language the user speaks, the description is classified by
    Gemini. If the API is unreachable, it falls back to language-agnostic
    structural hints (does the file exist on disk, was code provided).
    """
    desc        = (description or "").strip()
    file_exists = bool(file_path) and Path(file_path).exists()

    if desc:
        try:
            ctx = []
            if file_path:
                ctx.append(f"a file path is provided (exists on disk: {file_exists})")
            if code:
                ctx.append("an inline code snippet is provided")
            prompt = (
                "Classify a coding assistant request into exactly ONE intent word.\n"
                "The request may be written in ANY language.\n\n"
                f"Request: {desc}\n"
                + (f"Context: {'; '.join(ctx)}\n" if ctx else "")
                + "\nIntents:\n"
                "  write        = create new code from scratch\n"
                "  edit         = modify an existing file\n"
                "  explain      = describe what given code/file does\n"
                "  run          = execute an existing file\n"
                "  build        = write code, run it, and iterate until it works\n"
                "  screen_debug = analyze an error currently visible on the user's screen\n"
                "  optimize     = refactor / clean up / speed up existing code\n\n"
                "Reply with ONLY the intent word, nothing else."
            )
            ans = _get_gemini().generate_content(prompt).text.strip().lower()
            ans = ans.strip("`'\". \n")
            if ans in _VALID_INTENTS:
                return ans
        except Exception as e:
            print(f"[Code] Intent classification failed ({e}) — structural fallback")

    # Structural fallback — not tied to any language
    if file_exists:
        return "edit" if desc else "explain"
    if code:
        return "explain"
    return "write"

def _write(description: str, language: str, output_path: str, player=None) -> tuple[str, Path, str]:
    lang  = language or "python"
    model = _get_gemini()

    prompt = f"""You are an expert {lang} developer.
Write clean, working, well-commented {lang} code for the description below.

Rules:
- Output ONLY the code. No explanation, no markdown, no backticks.
- Add helpful inline comments.
- Handle errors and edge cases properly.
- Use modern best practices.

Description: {description}

Code:"""

    response = model.generate_content(prompt)
    code     = _clean_code(response.text)
    path     = _resolve_save_path(output_path, lang)
    status = _save_file(path, code, change_description=description)
    return code, path, status


def _fix_code(code: str, error_output: str, description: str) -> str:
    model  = _get_gemini()
    prompt = f"""You are an expert debugger.
The code below failed with the following error. Fix it.
Return ONLY the corrected code — no explanation, no markdown, no backticks.

Original goal: {description}

Error:
{error_output[:2000]}

Broken code:
{code}

Fixed code:"""

    response = model.generate_content(prompt)
    return _clean_code(response.text)


def _run_file(path: Path, args: list, timeout: int) -> str:
    interpreters = {
        ".py":  [sys.executable],
        ".js":  ["node"],
        ".ts":  ["ts-node"],
        ".sh":  ["bash"],
        ".ps1": ["powershell", "-File"],
        ".rb":  ["ruby"],
        ".php": ["php"],
    }
    interp = interpreters.get(path.suffix.lower())
    if not interp:
        return f"No interpreter for {path.suffix}."

    try:
        result = subprocess.run(
            interp + [str(path)] + (args or []),
            capture_output=True, text=True,
            encoding="utf-8", errors="replace",
            timeout=timeout, cwd=str(path.parent)
        )
        output = result.stdout.strip()
        error  = result.stderr.strip()
        parts  = []
        if output: parts.append(f"Output:\n{output}")
        if error:  parts.append(f"Stderr:\n{error}")
        return "\n\n".join(parts) if parts else "Executed with no output."

    except subprocess.TimeoutExpired:
        return f"Timed out after {timeout}s."
    except FileNotFoundError:
        return f"Interpreter not found: {interp[0]}."
    except Exception as e:
        return f"Execution error: {e}"


def _build(description, language, output_path, args, timeout, speak=None, player=None) -> str:
    if not description:
        return "Please describe what you want me to build, sir."

    if player:
        player.write_log("[Code] Build started...")

    lang = language or "python"

    try:
        code, path, status = _write(description, lang, output_path, player)
        if "[CONFIRMATION_PENDING]" in status or status.startswith("Refused:"):
            return f"Build stopped before running. {status}"
        print(f"[Code] ✅ Written: {path}")
    except Exception as e:
        msg = f"Could not write initial code: {e}"
        if speak: speak(msg)
        return msg

    last_output = ""
    for attempt in range(1, MAX_BUILD_ATTEMPTS + 1):
        print(f"[Code] 🔄 Attempt {attempt}/{MAX_BUILD_ATTEMPTS}")
        if player:
            player.write_log(f"[Code] Attempt {attempt}...")

        last_output = _run_file(path, args, timeout)

        if not _has_error(last_output):
            msg = (
                f"Build complete, sir. "
                f"The code is working after {attempt} attempt{'s' if attempt > 1 else ''}. "
                f"Saved to {path}."
            )
            if speak: speak(msg)
            return f"{msg}\n\nOutput:\n{last_output}"

        print(f"[Code] ⚠️ Error on attempt {attempt}, fixing...")
        if player:
            player.write_log(f"[Code] Fixing (attempt {attempt})...")

        try:
            code = _fix_code(code, last_output, description)
            _save_file(path, code)
        except Exception as e:
            msg = f"Could not fix code on attempt {attempt}: {e}"
            if speak: speak(msg)
            return msg

    msg = (
        f"I was unable to build a working version after {MAX_BUILD_ATTEMPTS} attempts, sir. "
        f"The last error was: {last_output[:200]}"
    )
    if speak: speak(msg)
    return f"{msg}\n\nLast code saved to: {path}"

def _write_action(description, language, output_path, player) -> str:
    if not description:
        return "Please describe what you want me to write, sir."
    if player:
        player.write_log("[Code] Writing code...")
    try:
        code, path, status = _write(description, language, output_path, player)
        if "[CONFIRMATION_PENDING]" in status:
            return f"Code prepared; waiting for your confirmation in the Jarvis window. {status}\n\nPreview:\n{_preview(code)}"
        if status.startswith("Refused:"):
            return status
        print(f"[Code] ✅ Written: {path}")
        return f"Code written. {status}\n\nPreview:\n{_preview(code)}"
    except Exception as e:
        return f"Could not generate code: {e}"


def _edit_action(file_path, instruction, player) -> str:
    if not file_path:
        return "Please provide a file path to edit, sir."
    if not instruction:
        return "Please describe what change to make, sir."

    content, err = _read_file(file_path)
    if err:
        return err

    if player:
        player.write_log("[Code] Editing file...")

    model  = _get_gemini()
    prompt = f"""You are an expert code editor.
Apply the following change to the code below.
Return ONLY the complete updated code — no explanation, no markdown, no backticks.

Change: {instruction}

Original code:
{content}

Updated code:"""

    try:
        response = model.generate_content(prompt)
        edited   = _clean_code(response.text)
    except Exception as e:
        return f"Could not edit code: {e}"

    status = _save_file(Path(file_path), edited, change_description=instruction)
    if "[CONFIRMATION_PENDING]" in status:
        print(f"[Code] Proposed self-code edit: {file_path} (awaiting human confirmation)")
        label = "Change prepared; it has NOT been saved yet. Confirm it in the Jarvis window."
    elif status.startswith("Refused:"):
        label = "The edit was refused; the original file was not changed."
    else:
        print(f"[Code] ✅ Edited: {file_path}")
        label = "File edited."
    return f"{label} {status}\n\nPreview:\n{_preview(edited)}"


def _explain_action(file_path, code, player) -> str:
    if file_path and not code:
        code, err = _read_file(file_path)
        if err:
            return err
    if not code:
        return "Please provide code or a file path to explain, sir."

    if player:
        player.write_log("[Code] Analyzing code...")

    model  = _get_gemini()
    prompt = f"""Explain what this code does in simple, clear language.
Focus on: what it does, how it works, and any important details.
Be concise — 3 to 6 sentences maximum.

Code:
{code[:4000]}

Explanation:"""

    try:
        response = model.generate_content(prompt)
        return response.text.strip()
    except Exception as e:
        return f"Could not explain code: {e}"


def _run_action(file_path, args, timeout, player) -> str:
    if not file_path:
        return "Please provide a file path to run, sir."
    p = Path(file_path)
    if not p.exists():
        return f"File not found: {file_path}"
    try:
        relative = p.resolve().relative_to(BASE_DIR.resolve())
    except ValueError:
        relative = None
    if relative is not None:
        is_jarvis_source = (
            (len(relative.parts) == 1 and relative.name in {"main.py", "ui.py"})
            or (
                len(relative.parts) >= 2
                and relative.parts[0] in {"actions", "core", "memory", "plugins"}
                and relative.suffix == ".py"
            )
        )
        if is_jarvis_source:
            return (
                "Refused: the code helper will not execute Jarvis's own source files. "
                "Changes must be reviewed, confirmed, and then loaded by restarting Jarvis."
            )
    if player:
        player.write_log(f"[Code] Running {p.name}...")
    return _run_file(p, args, timeout)


def _optimize_action(file_path, code, language, output_path, player) -> str:

    if file_path and not code:
        code, err = _read_file(file_path)
        if err:
            return err
    if not code:
        return "Please provide code or a file path to optimize, sir."

    if player:
        player.write_log("[Code] Optimizing code...")

    lang  = language or "python"
    model = _get_gemini()

    prompt = f"""You are an expert {lang} developer and code reviewer.
Optimize the following code for:
1. Performance — eliminate unnecessary operations, use efficient data structures
2. Readability — clear variable names, proper formatting, logical structure
3. Best practices — modern {lang} patterns, error handling, type hints if applicable
4. Remove dead code, redundant comments, and unnecessary complexity

Return ONLY the optimized code — no explanation, no markdown, no backticks.

Original code:
{code[:6000]}

Optimized code:"""

    try:
        response  = model.generate_content(prompt)
        optimized = _clean_code(response.text)
    except Exception as e:
        return f"Could not optimize code: {e}"

    # Kaydet
    if file_path:
        save_path = Path(file_path)
    else:
        save_path = _resolve_save_path(output_path, lang)

    status = _save_file(save_path, optimized, change_description="Optimize/refactor the requested code")
    if "[CONFIRMATION_PENDING]" in status:
        label = "Optimization prepared; it has NOT been saved yet. Confirm it in the Jarvis window."
    elif status.startswith("Refused:"):
        label = "The optimization was refused; the original file was not changed."
    else:
        print(f"[Code] ✅ Optimized: {save_path}")
        label = "Code optimized."

    original_lines  = len(code.splitlines())
    optimized_lines = len(optimized.splitlines())
    diff = original_lines - optimized_lines

    return (
        f"{label} {status}\n"
        f"Lines: {original_lines} → {optimized_lines} "
        f"({'−' if diff > 0 else '+'}{abs(diff)} lines)\n\n"
        f"Preview:\n{_preview(optimized)}"
    )


def _screen_debug_action(description, file_path, player, speak=None) -> str:

    if player:
        player.write_log("[Code] Taking screenshot for analysis...")

    print("[Code] 📸 Capturing screen for debug...")


    screenshot_path = _take_screenshot()
    if not screenshot_path:
        return "Could not take screenshot, sir. Please make sure PyAutoGUI is installed."


    file_content = ""
    if file_path:
        file_content, err = _read_file(file_path)
        if err:
            print(f"[Code] ⚠️ Could not read file: {err}")

    try:
        from google.genai import types

        image_bytes  = screenshot_path.read_bytes()
        image_base64 = _image_to_base64(screenshot_path)

        user_question = description or "What error or problem do you see on the screen? How can it be fixed?"

        context = ""
        if file_content:
            context = f"\n\nAdditionally, here is the related file content:\n```\n{file_content[:4000]}\n```"

        analysis_prompt = f"""You are an expert programmer and debugger analyzing a screenshot.

User's question: {user_question}{context}

Please:
1. Identify any errors, exceptions, or problems visible on the screen
2. Explain what is causing the problem in simple terms
3. Provide a concrete fix or solution
4. If there's code visible, show the corrected version

Be specific and actionable. If you see an error message, quote it exactly."""

        contents = [
            types.Part.from_bytes(data=image_bytes, mime_type="image/png"),
            analysis_prompt,
        ]

        response = gemini.call(contents, tier=gemini.SMART, timeout_ms=45_000)
        if response is None:
            return "Sir, I couldn't reach Gemini to analyse that screenshot."

        analysis = (response.text or "").strip()
        print(f"[Code] ✅ Screen analysis complete")

        try:
            screenshot_path.unlink()
        except Exception:
            pass

        if file_path and file_content:

            code_match = re.search(r"```[a-zA-Z]*\n(.*?)```", analysis, re.DOTALL)
            if code_match:
                fixed_code = code_match.group(1).strip()
                save_path  = Path(file_path)
                status = _save_file(
                    save_path,
                    fixed_code,
                    change_description=description or "Apply the code fix identified from the screen",
                )
                if "[CONFIRMATION_PENDING]" in status:
                    analysis += f"\n\nChange prepared for {file_path}; it has NOT been saved. Confirm it in the Jarvis window. {status}"
                elif status.startswith("Refused:"):
                    analysis += f"\n\nThe proposed change was refused. {status}"
                else:
                    analysis += f"\n\n✅ Fixed code has been saved to: {file_path}"
                    print(f"[Code] ✅ Fixed code saved: {file_path}")

        return analysis

    except Exception as e:

        try:
            screenshot_path.unlink()
        except Exception:
            pass
        return f"Screen analysis failed: {e}"


def code_helper(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None,
    speak=None
) -> str:
    """
    Called from main.py.

    parameters:
        action      : write | edit | explain | run | build | screen_debug | optimize | auto
        description : What the code should do / what change to make / what problem to analyze
        language    : Programming language (default: python)
        output_path : Where to save — user specifies full path or filename
        file_path   : Path to existing file (edit / explain / run / build / optimize)
        code        : Raw code string (explain/optimize without a file)
        args        : CLI argument list for run/build
        timeout     : Execution timeout in seconds (default: 30)
    """
    p           = parameters or {}
    action      = p.get("action", "auto").lower().strip()
    description = p.get("description", "").strip()
    language    = p.get("language", "python").strip()
    output_path = p.get("output_path", "").strip()
    file_path   = p.get("file_path", "").strip()
    code        = p.get("code", "").strip()
    args        = p.get("args", [])
    timeout     = int(p.get("timeout", 30))

    if action == "auto":
        action = _detect_intent(description, file_path, code)
        print(f"[Code] 🤖 Auto-detected: {action}")

    if action == "write":
        return _write_action(description, language, output_path, player)

    elif action == "edit":
        return _edit_action(
            file_path,
            description or p.get("instruction", ""),
            player
        )

    elif action == "explain":
        return _explain_action(file_path, code, player)

    elif action == "run":
        return _run_action(file_path, args, timeout, player)

    elif action == "build":
        return _build(description, language, output_path, args, timeout, speak, player)

    elif action == "optimize":
        return _optimize_action(file_path, code, language, output_path, player)

    elif action == "screen_debug":
        return _screen_debug_action(description, file_path, player, speak)

    else:
        return f"Unknown action: '{action}'. Use write, edit, explain, run, build, optimize, or screen_debug."


# ── Tool declaration (auto-discovered by core/action_loader.py) ──────────────
TOOL = {
    "name": "code_helper",
    "description": "Writes, edits, explains, runs, or builds code files. Can edit this Jarvis installation's own Python source when asked. Every in-project source edit is syntax-checked, shown as a diff preview, backed up, and requires the user's explicit CONFIRM button before saving. Never claim a Jarvis source change is saved until confirmation is given.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "write | edit | explain | run | build | auto (default: auto)"
            },
            "description": {
                "type": "STRING",
                "description": "What the code should do or what change to make"
            },
            "language": {
                "type": "STRING",
                "description": "Programming language (default: python)"
            },
            "output_path": {
                "type": "STRING",
                "description": "Where to save the file"
            },
            "file_path": {
                "type": "STRING",
                "description": "Path to existing file for edit/explain/run/build. For this Jarvis source, use a project-relative path such as main.py, ui.py, actions/open_app.py, or core/audio_devices.py."
            },
            "code": {
                "type": "STRING",
                "description": "Raw code string for explain"
            },
            "args": {
                "type": "STRING",
                "description": "CLI arguments for run/build"
            },
            "timeout": {
                "type": "INTEGER",
                "description": "Execution timeout in seconds (default: 30)"
            }
        },
        "required": [
            "action"
        ]
    },
    "handler": code_helper,
}
