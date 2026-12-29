"""One read-only request, piped to an isolated Python interpreter over SSH."""

import base64
import json
import os
import re
import stat
import sys
from collections import deque
from contextlib import ExitStack, contextmanager

DENIED = re.compile(
    r"^(?:\.git|\.hg|\.svn|\.coder|\.opencode|\.ssh|\.aws|\.gnupg|\.kube|\.netrc|\.npmrc|\.pypirc|"
    r"\.env(?:\..*)?|id_(?:rsa|ed25519|ecdsa)(?:\.pub)?|node_modules|\.venv|__pycache__)$|"
    r"\.(?:p12|pfx|pem|key|keystore|kdbx)$|(?:^|[_.-])(?:secrets?|credentials?|passwords?|"
    r"tokens?|api[-_]?keys?|auth)(?:[_.-]|$)",
    re.IGNORECASE,
)
BAD = re.compile(r'[\x00-\x1f\\/:*?"<>|\u202a-\u202e\u2066-\u2069]')
MAX_BYTES = 2 * 1024 * 1024
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def allowed(name):
    return (
        bool(name)
        and not BAD.search(name)
        and not DENIED.search(name)
        and not name.endswith((".", " "))
        and name.isprintable()
    )


def components(rel):
    parts = rel.split("/") if rel else []
    if len(parts) > 32 or len(rel) > 480 or not all(map(allowed, parts)):
        raise ValueError("path")
    return parts


@contextmanager
def directory(root, rel):
    with ExitStack() as stack:
        fd = root
        for name in components(rel):
            fd = os.open(name, DIR_FLAGS, dir_fd=fd)
            stack.callback(os.close, fd)
        yield fd


def entries(root, rel):
    with directory(root, rel) as fd, os.scandir(fd) as it:
        for e in it:
            if not allowed(e.name):
                continue
            folder = e.is_dir(follow_symlinks=False)
            if not folder and not e.is_file(follow_symlinks=False):
                continue
            path = rel + "/" + e.name if rel else e.name
            if len(path) <= 480:
                yield {"name": e.name, "rel": path, "dir": folder}


def tree(root, rel, pin=None):
    rows = []
    for i, item in enumerate(entries(root, rel)):
        if i >= 50000:
            raise ValueError("large")
        rows.append(item)
    rows.sort(key=lambda e: (not e["dir"], e["name"].casefold()))
    page = rows[:750]
    if pin and len(rows) > len(page):
        extra = next((x for x in rows[len(page) :] if x["name"] == pin), None)
        if extra:
            page[-1] = extra
    return {"items": page, "more": len(page) < len(rows)}


def find(root, query, exact=False):
    needle = query.strip().casefold()
    if not needle:
        return []
    queue = deque([""])
    found = []
    count = 0
    while queue:
        folder = queue.popleft()
        try:
            for item in entries(root, folder):
                count += 1
                if count > 75000:
                    if exact and len(found) < 2:
                        raise ValueError("large")
                    return found[:90]
                if item["dir"]:
                    if item["rel"].count("/") < 31:
                        queue.append(item["rel"])
                elif item["name"].casefold() == needle if exact else needle in item["rel"].casefold():
                    found.append(item["rel"])
                    if len(found) >= 90:
                        return found
        except OSError:
            continue
    return found


def locate(root, rel, by_name):
    parts = components(rel)
    if not parts:
        return None
    if by_name:
        matches = find(root, rel, True)
        if len(matches) > 1:
            return {"matches": matches}
        if matches:
            parts = components(matches[0])
    branches = []
    parent = ""
    for part in parts:
        branch = tree(root, parent, part)
        entry = next((x for x in branch["items"] if x["name"] == part), None)
        if entry is None:
            return None
        branches.append(branch)
        parent = entry["rel"]
    if entry["dir"]:
        branches.append(tree(root, parent))
    return {"rel": parent, "dir": entry["dir"], "branches": branches}


def read(root, rel):
    parts = components(rel)
    if not parts:
        raise ValueError("file")
    with directory(root, "/".join(parts[:-1])) as parent:
        meta = os.stat(parts[-1], dir_fd=parent, follow_symlinks=False)
        if not stat.S_ISREG(meta.st_mode):
            raise ValueError("file")
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(fd, "rb") as f:
            meta = os.fstat(f.fileno())
            if not stat.S_ISREG(meta.st_mode) or meta.st_size > MAX_BYTES:
                raise ValueError("file")
            data = f.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES or b"\0" in data:
                raise ValueError("file")
            return {"rel": rel, "text": data.decode("utf-8"), "bytes": len(data)}


def run(request):
    op = request["op"]
    rel = request.get("rel", "")
    with ExitStack() as stack:
        home = os.open(os.path.expanduser("~"), DIR_FLAGS)
        stack.callback(os.close, home)
        if op == "projects":
            # Project selection can see folder names only, never home files or links.
            folders = [
                e["name"] for e in entries(home, "") if e["dir"] and not e["name"].startswith(".")
            ]
            if len(folders) > 750:
                raise ValueError("large")
            return sorted(folders, key=str.casefold)
        if not request.get("root"):
            raise ValueError("path")
        root = stack.enter_context(directory(home, request["root"]))
        if op == "tree":
            return tree(root, rel)
        if op == "find":
            return find(root, request["query"])
        if op == "locate":
            return locate(root, rel, request.get("byName", False))
        if op == "file":
            return read(root, rel)
        raise ValueError("operation")


def main(encoded):
    try:
        request = json.loads(base64.b64decode(encoded, validate=True))
        answer = {"result": run(request)}
    except UnicodeError:
        answer = {"error": "file"}
    except ValueError as err:
        answer = {"error": str(err) if str(err) in ("file", "large", "path") else "invalid"}
    except (KeyError, OSError, TypeError):
        answer = {"error": "unavailable"}
    sys.stdout.buffer.write(
        json.dumps(answer, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    )


if __name__ == "__main__":
    main(CODER_REQUEST)  # noqa: F821 - remote.py prepends the request before running this helper.
