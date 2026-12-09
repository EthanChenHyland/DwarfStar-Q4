"""DwarfStar Q4 command approval categories; OS confinement remains authoritative.
This is an intent gate, not a proof of arbitrary program behavior. Unknown shell
indirection is confirmed; existing workspace-local programs keep normal access.
"""

from pathlib import Path
import json, os, re, shlex, sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from dsq4.approval_policy import mode


# git's global options that take a separate value (git [-C dir] [-c k=v] ... <command>).
GIT_VALUE_OPTIONS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--exec-path", "--super-prefix", "--list-cmds"}
# Programs that run the command after them: env (and its assignments/options), command, exec, nohup, time, nice,
# xargs and timeout (whose duration comes first).
WRAPPERS = {"env", "command", "exec", "nohup", "time", "nice", "xargs", "builtin", "caffeinate"}


def segments(text):
    """The simple commands of a shell line, as token lists, split at ; & | && || and newlines (M10)."""
    lexer = shlex.shlex(text, posix=True, punctuation_chars=";&|")
    lexer.whitespace_split = True
    lexer.commenters = ""
    current, found = [], []
    for token in lexer:
        if token and set(token) <= set(";&|"):
            if current:
                found.append(current)
            current = []
        else:
            current.append(token)
    if current:
        found.append(current)
    return found


# A here-document operator (<<WORD, <<-WORD, <<'WORD', <<"WORD"), not a here-string (<<<) or a shift such as 1<<2.
HEREDOC = re.compile(r"(?<!<)<<(-?)[ \t]*(?:'([^'\n]+)'|\"([^\"\n]+)\"|\\?([A-Za-z_][A-Za-z0-9_]*))")
SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "fish", "source", "."}


def heredocs(text):
    """Split a shell line into its command text and the bodies of its here-documents (M12).

    A body is stdin data (Python, JavaScript, file contents), not arguments, so its words are only checked when they
    name a real path (path_shaped). A body read by a shell (sh, bash, zsh ...) is commands and stays in the command
    text, as does an unterminated one."""
    lines = text.split("\n")
    command, bodies, index = [], [], 0
    while index < len(lines):
        line = lines[index]
        command.append(line)
        index += 1
        found = [(m.group(1), m.group(2) or m.group(3) or m.group(4)) for m in HEREDOC.finditer(line)]
        if not found:
            continue
        try:
            words = [w for segment in segments(line) for w in segment]
        except ValueError:
            words = re.split(r"[\s;&|]+", line)
        read_by_shell = any(w.rsplit("/", 1)[-1] in SHELLS for w in words)
        for dash, word in found:
            end = index
            while end < len(lines) and (lines[end].lstrip("\t") if dash else lines[end]) != word:
                end += 1
            if end >= len(lines):
                break  # unterminated: the rest stays command text
            body = lines[index:end]
            if read_by_shell:
                command.extend(body)
            else:
                bodies.append("\n".join(body))
            command.append(lines[end])
            index = end + 1
    return "\n".join(command), bodies


def path_shaped(token):
    """Whether a word names a path: a ~ or .. escape, or an absolute path whose first component exists at the
    filesystem root (/Users/..., /etc/...) or is . or .. (both the root). Operators and literals that merely contain
    slashes do not: Python // and //=, division, // and /* comments, regex literals such as /foo/ (M12). Applied to
    here-document words and to absolute command words; a bare / or // command word is handled as the root."""
    if token in ("..", "~") or token.startswith(("../", "~/")):
        return True
    if not token.startswith("/"):
        return False
    first = token.lstrip("/").split("/", 1)[0]
    return bool(first) and (first in (".", "..") or os.path.lexists("/" + first))


def git_push(text):
    """Whether any simple command of the line runs `git push` (also `git-push`, after git's global options, behind
    the wrappers above, or as an alias to push defined on the same line). M10: denied outright in Workspace Auto and
    Ask; Q4's git configuration also rewrites every push URL to a helper that does not exist (boundary.environment),
    so a push this parser cannot see still fails before any remote is contacted."""
    try:
        commands = segments(text.replace("\n", "\n;"))
    except ValueError:
        return bool(re.search(r"\bgit\b[^\n;|&]*\bpush\b", text))
    for tokens in commands:
        index = 0
        while index < len(tokens):
            word = tokens[index]
            name = word.rsplit("/", 1)[-1]
            if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", word) or name in WRAPPERS or (word.startswith("-") and index and
                                                                                          tokens[index - 1].rsplit("/", 1)[-1] in WRAPPERS):
                index += 1
            elif name == "timeout" and index + 1 < len(tokens):
                index += 2
            else:
                break
        if index >= len(tokens):
            continue
        name = tokens[index].rsplit("/", 1)[-1]
        if name == "git-push":
            return True
        if name != "git":
            continue
        rest = tokens[index + 1:]
        position = 0
        while position < len(rest) and rest[position].startswith("-"):
            option = rest[position]
            if option == "-c" and position + 1 < len(rest) and re.match(r"alias\.", rest[position + 1], re.I) and "push" in rest[position + 1].lower():
                return True
            position += 2 if option in GIT_VALUE_OPTIONS else 1
        if position < len(rest):
            sub = rest[position].lower()
            if sub == "push":
                return True
            after = [r.lower() for r in rest[position + 1:]]
            if sub == "config" and (any("alias." in r for r in after) and any("push" in r for r in after)
                                    or any("pushurl" in r or "pushinsteadof" in r for r in after)):
                return True
            if sub == "remote" and "set-url" in after and "--push" in after:
                return True
    return False


# Q4's own git settings (boundary.environment) are not the agent's to override or clear. Full Auto keeps the
# operator's SSH, askpass and global configuration, so there only the variables that could undo the push rewrite count.
GIT_TAMPERING = r"\bGIT_(?:CONFIG_(?:COUNT|KEY_\d+|VALUE_\d+|PARAMETERS|GLOBAL|NOSYSTEM|SYSTEM)|CONFIG|SSH_COMMAND|SSH|ASKPASS|EXEC_PATH)\b"
GIT_TAMPERING_FULL_AUTO = r"\bGIT_(?:CONFIG_(?:COUNT|KEY_\d+|VALUE_\d+|PARAMETERS|GLOBAL|NOSYSTEM|SYSTEM)|CONFIG|EXEC_PATH)\b"


def git_refusal(text, selected):
    """M10's git push denial, in every approval mode since M12 (Ask and Full Auto previously returned before it)."""
    if re.search(GIT_TAMPERING_FULL_AUTO if selected == "full_auto" else GIT_TAMPERING, text):
        return "git_policy_tampering"
    if git_push(text):
        return "git_push"
    return None


def decision(command, workspace, approval_mode=None):
    selected = mode(approval_mode)

    def answer(tier, category, policy="prompt", blocked=False):
        return {"tier": tier, "category": category, "policy": policy, "sandbox_blocked": blocked}

    text = str(command)
    if selected in ("full_auto", "ask"):
        refused = git_refusal(text, selected)
        if refused:
            # No approval dialog: nothing can grant it. The shell refuses every sandbox_blocked command (shell.restricted).
            return answer(4, refused, "allow", blocked=True)
    if selected == "full_auto":
        return {"tier": 0, "category": "full_auto", "policy": "allow", "sandbox_blocked": False}
    if selected == "ask":
        return {"tier": 0, "category": "ask", "policy": "prompt", "sandbox_blocked": False}

    low = text.lower()
    root = Path(workspace).resolve()
    if re.search(
        r"\b(sudo|security|dscl|csrutil|spctl)\b|keychain|\.ssh\b|id_(?:rsa|ed25519)|\.aws\b|\.netrc\b|\.git-credentials|cookies?(?:\.sqlite|\.db|\b)|login data|password|credential|secret[_-]?access|authorization|bearer|access[_-]?token|api[_-]?key",
        low,
    ):
        return answer(4, "credentials_or_security", blocked=True)
    if re.search(r"\b(?:launchctl|crontab)\b|launchagents|launchdaemons|\.(?:zshrc|zprofile|bashrc|bash_profile|profile)\b|/etc/", low):
        return answer(3, "persistent_system_configuration", blocked=True)
    if re.search(
        r"\bbrew\b|\b(?:npm|pnpm|bun)\b[^\n;&|]*(?:--global\b|(?:^|\s)-g(?:\s|$))|\bpip\d?\s+install\b(?![^\n;&|]*--target)|\binstaller\b",
        low,
    ):
        return answer(3, "system_package_install", blocked=True)
    refused = git_refusal(text, selected)
    if refused:
        return answer(4, refused, "allow", blocked=True)
    if re.search(
        r"\bgit\b[^\n;]*\bsend-email\b|\b(?:npm|pnpm|bun)\b[^\n;]*\bpublish\b|\b(?:gh|glab)\b[^\n;]*\b(?:create|delete|upload|merge|edit|close)\b|\b(?:vercel|netlify|firebase|flyctl|wrangler|terraform|kubectl|aws|gcloud|az|ssh|scp|sftp|rsync)\b|\bdeploy\b",
        low,
    ):
        return answer(3, "remote_side_effect")
    if re.search(
        r"\b(?:curl|wget)\b[^\n;]*(?:\s-[xX]\s*(?:POST|PUT|PATCH|DELETE)|--request\s+(?:POST|PUT|PATCH|DELETE)|\s-(?:d|F|T)(?:\s|[^\s])|--(?:data|form|upload-file|post-data))|\b(?:method[\x22\x27]?\s*[:=]\s*[\x22\x27]?(?:post|put|patch|delete)|sendmail|osascript|imessage)\b",
        text,
        re.I,
    ):
        return answer(3, "external_write_or_message")
    if re.search(r"0\.0\.0\.0|--host\s+(?:::|\*)|--user-data-dir[^\n;]*(?:application support|library/)", low):
        return answer(4, "public_bind_or_personal_browser")
    if re.search(
        r"\beval\b|\b(?:bash|zsh|sh)\s+-c\b|\$\(|`|\bbase64\b[^\n;]*\b(?:--decode|-d)\b|\b(?:curl|wget)\b[^\n]*\|\s*(?:sh|bash|zsh)", text
    ):
        return answer(3, "shell_indirection")
    try:
        shlex.split(text, posix=True)
    except ValueError:
        return answer(3, "unparsed_shell")
    # Explicit path targets outside the workspace require confirmation. Executable,
    # installed toolchain and public URL references are not write targets.
    # M12: every word of the command text is a candidate; a here-document body (stdin data such as Python's
    # `7 // 2`) contributes only the words that name a real path.
    command_text, bodies = heredocs(text)
    try:
        tokens = shlex.split(command_text, posix=True)
    except ValueError:
        return answer(3, "unparsed_shell")
    for body in bodies:
        try:
            words = shlex.split(body, posix=True)
        except ValueError:
            words = body.split()
        tokens += [w for w in words if path_shaped(w)]
    tools = Path(__file__).resolve().parent
    for token in tokens:
        if token in ["..", "~"] or token.startswith(("../", "~/")) or re.fullmatch(r"/+", token):
            return answer(4, "outside_workspace_path", blocked=True)
        # M12: an absolute word is a path only if it could name something here (path_shaped), so a quoted '// TODO'
        # or a sed address /foo/d is not one; a bare / or // argument above is still the root.
        if token.startswith("/") and path_shaped(token) and not token.startswith(("/opt/homebrew/bin/", "/usr/bin/", "/bin/", "/usr/sbin/", "/dev/null")):
            target = Path(token).resolve()
            if not target.is_relative_to(root) and not target.is_relative_to(tools):
                return answer(4, "outside_workspace_path", blocked=True)
    if re.search(r"\b(?:rm|rmdir|unlink|find)\b", low):
        return answer(1, "workspace_file_management", "allow")
    if re.search(r"\b(?:npm|npx|pnpm|bunx?|pip|uv)\b", low):
        return answer(2, "workspace_dependencies", "allow")
    if re.search(r"\b(?:dwarf-browser|playwright|puppeteer|chrome|http\.server)\b|127\.0\.0\.1|localhost", low):
        return answer(2, "browser_or_localhost", "allow")
    if re.search(r"\b(?:curl|wget)\b|https?://", low):
        return answer(2, "public_fetch", "allow")
    if re.search(r"\bgit\b", low):
        return answer(1, "local_git", "allow")
    return answer(1, "workspace_development", "allow")


if __name__ == "__main__":
    try:
        data = json.load(sys.stdin)
        print(json.dumps(decision(data["command"], data["workspace"], data.get("approval_mode"))))
    except Exception:
        print(json.dumps({"tier": 4, "category": "policy_unavailable", "policy": "prompt", "sandbox_blocked": True}))
