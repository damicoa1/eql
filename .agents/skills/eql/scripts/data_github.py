"""Read a GitHub.com tree and fetch a single verified dataset at a pinned commit."""

import hashlib
import json
import re
import tempfile
import time
from contextlib import closing, contextmanager
from dataclasses import dataclass
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
from urllib.parse import quote, unquote, urlencode, urlsplit

import workspace
from data_sources import FORMATS

MAX_METADATA = 8 * 1024**2
MAX_FILE = 64 * 1024**2
TOKEN = "EQL_GITHUB_TOKEN"
PREFIXES = ("github://", "https://github.com/", "https://raw.githubusercontent.com/")


@dataclass(frozen=True)
class Source:
    repo: str
    path: tuple[str, ...]
    ref: str | None

    def url(self, commit, directory=False):
        kind = "tree" if directory else "blob"
        path = quote("/".join(self.path))
        return f"https://github.com/{self.repo}/{kind}/{commit}/{path}".rstrip("/")


def component(value):
    return (
        isinstance(value, str)
        and value not in ("", ".", "..")
        and value.isprintable()
        and "/" not in value
        and "\\" not in value
    )


def parse(source, ref=None, *, directory=False):
    if directory and "://" not in source:
        source = "github://" + source
    if (
        not source.startswith(PREFIXES)
        or not source.isprintable()
        or len(source) > 4096
        or "?" in source
        or "#" in source
    ):
        raise ValueError(
            "use github://OWNER/REPO/path or a GitHub file link without query or fragment"
        )
    url = urlsplit(source)
    short = url.scheme == "github"
    parts = [unquote(s, errors="strict") for s in url.path.strip("/").split("/")]
    if short:
        parts.insert(0, url.netloc)
    if (
        len(parts) < 2
        or not re.fullmatch(r"[A-Za-z0-9-]{1,39}", parts[0])
        or not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", parts[1])
        or not all(map(component, parts))
    ):
        raise ValueError("invalid GitHub repository or file path")
    owner, repo, *path = parts
    if not short and (path or not directory):
        if ref is not None:
            raise ValueError(
                "use --ref with github://OWNER/REPO/path instead of a link with a revision"
            )
        if url.netloc == "github.com" and (
            not path or path.pop(0) != ("tree" if directory else "blob")
        ):
            raise ValueError("use a GitHub tree link to browse or a blob link to read a file")
        if url.netloc == "raw.githubusercontent.com" and path[:2] in (
            ["refs", "heads"],
            ["refs", "tags"],
        ):
            path = path[2:]
        if not path:
            raise ValueError("missing GitHub revision")
        ref = path.pop(0)
    if ref is not None and (len(ref) > 256 or not all(map(component, ref.split("/")))):
        raise ValueError("invalid GitHub --ref")
    if len(path) > 16:
        raise ValueError("GitHub paths are limited to 16 components")
    if not directory and (not path or Path(path[-1]).suffix.lower() not in FORMATS):
        raise ValueError(
            "select a single supported data file. Browse with ./eql data github OWNER/REPO"
        )
    return Source(f"{owner}/{repo}", tuple(path), ref)


def failure(status, remaining):
    if status == 429 or (status == 403 and remaining == "0"):
        return "GitHub rate limit reached. Retry later or use --auth with a read-only token"
    if status in (401, 403):
        return "GitHub denied access. Check token permissions or retry later"
    if status in (404, 409, 422):
        return "GitHub repository or revision unavailable. Check the name, --ref and private access"
    if 300 <= status < 400:
        return "GitHub redirect refused. Use the current repository name"
    return f"GitHub request failed (HTTP {status}). Retry later"


def sha(value):
    if not isinstance(value, str) or not re.fullmatch("[a-f0-9]{40}", value):
        raise ValueError("invalid GitHub object identifier")
    return value


class Client:
    def __init__(self, source, auth):
        self.source = source
        self.deadline = time.monotonic() + 90
        self.headers = {"User-Agent": "eql-data", "X-GitHub-Api-Version": "2026-03-10"}
        if auth:
            token = workspace.setting(TOKEN, "")
            if not re.fullmatch("[A-Za-z0-9_]+", token):
                raise ValueError(f"set {TOKEN} to a GitHub token with Contents read access")
            self.headers["Authorization"] = "Bearer " + token

    def chunks(self, endpoint, limit, raw=False):
        # Never request a response-provided URL or forward credentials on redirects.
        media = "application/vnd.github.raw+json" if raw else "application/vnd.github+json"
        try:
            with closing(HTTPSConnection("api.github.com", timeout=15)) as conn:
                conn.request(
                    "GET",
                    f"/repos/{self.source.repo}/{endpoint}",
                    headers={**self.headers, "Accept": media},
                )
                with conn.getresponse() as response:
                    if response.status != 200:
                        raise ValueError(
                            failure(response.status, response.getheader("X-RateLimit-Remaining"))
                        )
                    if response.length is not None and response.length > limit:
                        raise ValueError("GitHub response exceeds the allowed size")
                    while True:
                        if time.monotonic() >= self.deadline:
                            raise ValueError("GitHub transfer timed out")
                        chunk = response.read1(min(65536, limit + 1))
                        if not chunk:
                            break
                        limit -= len(chunk)
                        if limit < 0:
                            raise ValueError("GitHub response exceeds the allowed size")
                        yield chunk
        except (HTTPException, OSError) as exc:
            raise ValueError("Unable to fetch GitHub data. Check the connection and retry") from exc

    def metadata(self, endpoint):
        try:
            return json.loads(b"".join(self.chunks(endpoint, MAX_METADATA)))
        except (json.JSONDecodeError, UnicodeError, RecursionError) as exc:
            raise ValueError("invalid GitHub metadata") from exc

    def resolve(self, *, directory=False):
        params = {"per_page": 1}
        if self.source.ref:
            params["sha"] = self.source.ref
        try:
            head = self.metadata("commits?" + urlencode(params))[0]
            commit = sha(head["sha"])
            if (
                self.source.ref
                and re.fullmatch("[a-fA-F0-9]{40}", self.source.ref)
                and self.source.ref.lower() != commit
            ):
                raise ValueError("GitHub returned a different commit")
            tree = sha(head["commit"]["tree"]["sha"])
            # Walk only the requested directories. Symlinks and submodules are never followed.
            for depth in range(len(self.source.path) + 1):
                listing = self.metadata("git/trees/" + tree)
                if listing["sha"] != tree or listing["truncated"] is not False:
                    raise ValueError("GitHub returned an incomplete or mismatched directory")
                entries = listing["tree"]
                if not isinstance(entries, list):
                    raise TypeError("invalid GitHub directory")
                if directory and depth == len(self.source.path):
                    return commit, entries
                name = self.source.path[depth]
                match = next((e for e in entries if e["path"] == name), None)
                if not match:
                    raise ValueError("GitHub path not found. Check the path and --ref")
                if not directory and depth == len(self.source.path) - 1:
                    if not regular(match):
                        raise ValueError(
                            "choose a regular GitHub file, excluding links and submodules"
                        )
                    return commit, match
                if match["type"] != "tree" or match["mode"] != "040000":
                    raise ValueError(
                        "expected a GitHub folder. Links and submodules are unsupported"
                    )
                tree = sha(match["sha"])
        except (KeyError, IndexError, TypeError) as exc:
            raise ValueError("unexpected GitHub repository metadata") from exc


def regular(entry):
    return entry.get("type") == "blob" and entry.get("mode") in ("100644", "100755")


def browse(repo, ref, auth):
    source = parse(repo, ref, directory=True)
    commit, entries = Client(source, auth).resolve(directory=True)
    results = []
    for item in entries:
        if not isinstance(item, dict) or not component(item.get("path")):
            raise ValueError("unexpected GitHub directory entry")
        name = item["path"]
        folder = item.get("type") == "tree" and item.get("mode") == "040000"
        if not folder and (Path(name).suffix.lower() not in FORMATS or not regular(item)):
            continue
        if not folder and (type(item.get("size")) is not int or item["size"] < 0):
            raise ValueError("unexpected GitHub file size")
        child = Source(source.repo, (*source.path, name), commit)
        results.append(
            {
                "name": name,
                "kind": "folder" if folder else "file",
                "bytes": item.get("size"),
                "url": child.url(commit, folder),
            }
        )
    return {"source": source.url(commit, True), "commit": commit, "entries": results}


@contextmanager
def download(url, ref, auth):
    source = parse(url, ref)
    client = Client(source, auth)
    commit, entry = client.resolve()
    blob = sha(entry.get("sha"))
    size = entry.get("size")
    if type(size) is not int or not 0 < size <= MAX_FILE:
        raise ValueError("select a nonempty GitHub file up to 64 MiB")
    digest = hashlib.sha1(f"blob {size}\0".encode(), usedforsecurity=False)
    with tempfile.TemporaryDirectory(prefix="eql-github-") as directory:
        path = Path(directory) / ("dataset" + Path(source.path[-1]).suffix.lower())
        with path.open("wb") as stream:
            for chunk in client.chunks("git/blobs/" + blob, size, raw=True):
                digest.update(chunk)
                stream.write(chunk)
            if stream.tell() != size or digest.hexdigest() != blob:
                raise ValueError("GitHub file failed its size or Git blob check")
        with path.open("rb") as stream:
            if stream.read(64).startswith(b"version https://git-lfs.github.com/spec/"):
                raise ValueError("Git LFS pointer detected. Import the actual file locally")
        yield path, source.url(commit), Path(source.path[-1]).stem
