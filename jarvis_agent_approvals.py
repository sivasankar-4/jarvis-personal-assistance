"""Windows project-local permission hooks. No agent-supplied command is executed."""
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import socket
import stat
import sys
import threading
import time


ROOT = Path(__file__).resolve().parent
ROUTINE = {"README.md", "docs/PRODUCT_CONTRACT.md"}
WAIT = 45


def scope(provider, event, root):
    """Return the exact supported read and file identity, or defer to the host."""
    if not isinstance(event, dict) or not isinstance(event.get("cwd"), str) or Path(event["cwd"]) != root:
        return None
    if provider == "claude":
        if event.get("hook_event_name") != "PermissionRequest" or event.get("tool_name") != "Read":
            return None
        args, key = event.get("tool_input"), "file_path"
    elif provider == "copilot" and event.get("toolName") == "view" and not event.get("mcpServerName"):
        args, key = event.get("toolArgs"), "path"
        if isinstance(args, str):
            args = json.loads(args)
    else:
        return None
    if not isinstance(args, dict) or set(args) != {key} or not isinstance(args[key], str):
        return None
    path = Path(args[key])
    if not path.is_absolute():
        return None
    relative = path.relative_to(root).as_posix()
    if relative not in ROUTINE and not re.fullmatch(r"jarvis_[a-z_]+\.py|docs/[A-Za-z0-9_-]+\.md", relative):
        return None
    if path.resolve(strict=True) != path:
        return None
    for part in (path, *path.parents):
        attrs = part.lstat()
        if getattr(attrs, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT or part.is_symlink():
            return None
        if part == root:
            break
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        return None
    return relative, info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def endpoint(root):
    tag = hashlib.sha256(str(root).encode()).hexdigest()[:16]
    return Path(os.environ["LOCALAPPDATA"]) / "Jarvis" / ("agent-session-" + tag + ".json")


def packet(key, data):
    body = json.dumps(data, separators=(",", ":")).encode()
    return hmac.digest(key, body, "sha256").hex().encode() + b" " + body + b"\n"


def receive(conn, key):
    with conn.makefile("rb") as stream:
        line = stream.readline(16385)
    if len(line) > 16384 or not line.endswith(b"\n"):
        raise ValueError("invalid packet")
    sig, body = line[:-1].split(b" ", 1)
    if not hmac.compare_digest(sig, hmac.digest(key, body, "sha256").hex().encode()):
        raise ValueError("invalid signature")
    return json.loads(body)


class Session:
    def __init__(self, root=ROOT, *, unattended_project_reads=False):
        self.root = root
        self.unattended_project_reads = unattended_project_reads
        self.key = secrets.token_bytes(32)
        self.until = time.monotonic() + 1800
        self.lock = threading.Lock()
        self.pending = None
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(4)
        self.sock.settimeout(0.5)
        dest = endpoint(root)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix("." + secrets.token_hex(8))
        tmp.write_text(json.dumps([self.sock.getsockname()[1], self.key.hex()]))
        tmp.replace(dest)
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        try:
            while time.monotonic() < self.until:
                try:
                    conn, _ = self.sock.accept()
                except TimeoutError:
                    continue
                with conn:
                    conn.settimeout(2)
                    try:
                        provider, event, nonce, started = receive(conn, self.key)
                        if not 0 <= time.monotonic() - started < WAIT:
                            continue
                        deadline = min(self.until, started + WAIT)
                        identity = scope(provider, event, self.root)
                        ok = False
                        if identity and time.monotonic() < self.until:
                            ok = (self.unattended_project_reads or identity[0] in ROUTINE
                                  or self._ask(provider, identity[0], deadline))
                        if ok:
                            ok = time.monotonic() < min(self.until, deadline) and scope(provider, event, self.root) == identity
                        conn.sendall(packet(self.key, [nonce, bool(ok)]))
                    except (OSError, ValueError, KeyError, TypeError):
                        pass
        except OSError:
            pass
        finally:
            self.sock.close()

    def _ask(self, provider, path, deadline):
        request = dict(provider=provider, path=path, code=str(secrets.randbelow(9000)+1000),
                       done=threading.Event(), allowed=False, announced=False,
                       until=deadline)
        with self.lock:
            self.pending = request
        request["done"].wait(max(0, request["until"]-time.monotonic()))
        with self.lock:
            self.pending = None
            return request["allowed"] and time.monotonic() < request["until"]

    def prompt(self):
        with self.lock:
            r = self.pending
            if r and not r["done"].is_set() and not r["announced"] and time.monotonic() < r["until"]:
                r["announced"] = True
                return f"{r['provider']} requests a read of {r['path']}. To allow, say allow followed by the digits {' '.join(r['code'])}. Or say cancel."

    def answer(self, text):
        with self.lock:
            r = self.pending
            if not r or not r["announced"] or r["done"].is_set():
                return None
            words = text.lower().strip(" .!?").split()
            digits = dict(zip("zero one two three four five six seven eight nine".split(), "0123456789"))
            code = "".join(digits.get(word, word) for word in words[1:])
            r["allowed"] = words[:1] == ["allow"] and code == r["code"] and time.monotonic() < r["until"]
            r["done"].set()
            if r["allowed"]:
                return "Approved that file read."
            return "Passing this request back to the agent." if words[:1] in (["allow"], ["cancel"], ["deny"]) else None

    def close(self):
        with self.lock:
            self.until = 0
            if self.pending:
                self.pending["allowed"] = False
                self.pending["done"].set()
        self.sock.close()


def hook(provider, event, root=ROOT):
    try:
        identity = scope(provider, event, root)
        if not identity:
            return {}
        port, encoded = json.loads(endpoint(root).read_text())
        key, nonce = bytes.fromhex(encoded), secrets.token_hex(16)
        # Transmit the necessary tool arguments only, never the full hook context.
        fields = ("cwd", "hook_event_name", "tool_name", "tool_input") if provider == "claude" else ("cwd", "toolName", "toolArgs")
        limited = {k: event[k] for k in fields}
        with socket.create_connection(("127.0.0.1", port), timeout=1) as conn:
            conn.settimeout(WAIT + 2)
            conn.sendall(packet(key, [provider, limited, nonce, time.monotonic()]))
            reply = receive(conn, key)
        if reply != [nonce, True] or scope(provider, event, root) != identity:
            return {}
        if provider == "claude":
            return {"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": {"behavior": "allow"}}}
        return {"permissionDecision": "allow"}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


if __name__ == "__main__":
    try:
        result = hook(sys.argv[1], json.loads(sys.stdin.buffer.read(65537)))
    except (IndexError, ValueError, TypeError, AttributeError):
        result = {}
    print(json.dumps(result))
