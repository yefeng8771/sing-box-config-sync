#!/usr/bin/env python3
"""Multi-source sync: pull partial files from GitHub repos / Gists into sources/.

Reads sources.json, fetches each source via `git` sparse-checkout (for repo
sub-directories) or `git clone` (for public gists, avoiding REST API rate
limits), writes the results into their dest dirs, and records each source's
commit/version into .sync-meta.json.

This script ONLY synchronizes files and metadata. It does NOT git commit — the
CI workflow is responsible for committing validated changes to main.

Source types:
  - "github": clone repo@branch with --sparse, checkout the given path(s),
              copy each path's contents to its dest.
              `path` (string) is the legacy single-path form, equivalent to
              `paths: [{"path": <path>, "dest": <dest>}]`.
              `paths` (array of {path, dest}) syncs several sub-directories
              of one repo in a single clone.
  - "gist"  : clone public gist via git, copy files into `dest`
"""
import json
import hashlib
import re
from datetime import datetime, timezone
import os
import shutil
import ssl
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCES_FILE = ROOT / "sources.json"
META_FILE = ROOT / ".sync-meta.json"
_CTX = ssl.create_default_context()


def _http_get(url, token=None, accept="application/vnd.github+json", anon_on_auth_error=False):
    """GET a URL and return bytes.

    If anon_on_auth_error is set and the token yields 401/403, retry
    anonymously. Public gists / API resources are readable without auth; the
    Actions-injected GITHUB_TOKEN has no `gist` scope and returns 403 on gists.
    """
    headers = {"User-Agent": "sing-box-config-sync", "Accept": accept}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=180, context=_CTX) as resp:
            return resp.read()
    except urllib.error.HTTPError as exc:
        if anon_on_auth_error and token and exc.code in (401, 403):
            print(f"  (token auth got {exc.code}; retrying anonymously)")
            anon_req = urllib.request.Request(url, headers={
                "User-Agent": "sing-box-config-sync", "Accept": accept,
            })
            with urllib.request.urlopen(anon_req, timeout=180, context=_CTX) as resp:
                return resp.read()
        raise


def _run(cmd, cwd=None):
    print(f"  $ {' '.join(cmd)}")
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if proc.returncode != 0:
        sys.stderr.write(f"  STDOUT: {proc.stdout}\n  STDERR: {proc.stderr}\n")
        raise RuntimeError(f"command failed ({proc.returncode}): {' '.join(cmd)}")
    return proc.stdout


def safe_replace(src_dir: Path, dest: Path):
    """Atomically replace `dest` with contents of `src_dir`.

    Copies into a sibling temp dir first, so a failure mid-copy leaves the
    existing `dest` untouched.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_dest = dest.parent / (dest.name + ".sync-tmp")
    if tmp_dest.exists():
        shutil.rmtree(tmp_dest)
    # Always exclude .git: for whole-repo mirrors (empty `path`) the source
    # dir is the clone root and would otherwise copy the upstream's .git.
    shutil.copytree(src_dir, tmp_dest, ignore=shutil.ignore_patterns(".git"))
    if dest.exists():
        shutil.rmtree(dest)
    tmp_dest.rename(dest)


def _source_paths(src):
    """Return [(path, dest_path)] for a github source.

    Legacy: `path` (string) + `dest`  -> single entry, old behavior.
    New: `paths` (array of {path, dest}) -> one entry per path.
    """
    if "paths" in src:
        return [(p["path"].strip("/"), ROOT / p["dest"]) for p in src["paths"]]
    return [(src.get("path", "").strip("/"), ROOT / src["dest"])]


def sync_github(src, token):
    repo = src["repo"]
    branch = src["branch"]
    name = src["name"]
    entries = _source_paths(src)
    paths = [p for p, _ in entries]
    work = ROOT / f".tmp-{name}"
    if work.exists():
        shutil.rmtree(work)
    url = f"https://github.com/{repo}.git"
    # --filter=blob:none + --depth=1 + --sparse: minimal download, only the paths we need
    _run(["git", "clone", "--filter=blob:none", "--sparse", "--depth=1",
          "-b", branch, url, str(work)])
    if src.get("discover_version_dirs"):
        # List top-level directories from the cloned commit, not the checkout.
        tree = _run(["git", "-C", str(work), "ls-tree", "--name-only", "-d", "HEAD"])
        versions = discover_version_dirs(tree.splitlines())
        if not versions:
            raise RuntimeError(f"no version directories found in {repo}@{branch}")
        nonempty = versions
    else:
        versions = []
        nonempty = [p for p in paths if p]
    if nonempty:
        _run(["git", "-C", str(work), "sparse-checkout", "set"] + nonempty)
    else:
        # path empty => mirror the whole branch tree: drop sparse so every
        # blob/dir is materialized (clone used --filter=blob:none + --sparse).
        _run(["git", "-C", str(work), "sparse-checkout", "disable"])
    commit = _run(["git", "-C", str(work), "rev-parse", "HEAD"]).strip()
    total_files = 0
    if src.get("discover_version_dirs"):
        # Build the entire selected set before replacing the target. A missing
        # directory can never publish a partial pk-box tree.
        stage = ROOT / f".tmp-{name}-selected"
        if stage.exists():
            shutil.rmtree(stage)
        previous = ROOT / src["dest"]
        if previous.exists():
            shutil.copytree(previous, stage)
        else:
            stage.mkdir()
        for folder in versions:
            source = work / folder
            if not source.is_dir():
                raise RuntimeError(f"missing discovered directory: {folder}")
            target = stage / folder
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(source, target)
        total_files = sum(1 for item in stage.rglob("*") if item.is_file())
        safe_replace(stage, ROOT / src["dest"])
        shutil.rmtree(stage)
        entries = []
    for path, dest in entries:
        src_dir = work / path if path else work
        if not src_dir.exists():
            raise RuntimeError(f"path '{path}' not found in {repo}@{branch}")
        total_files += sum(1 for _ in src_dir.rglob("*")
                           if _.is_file() and ".git" not in _.parts)
        safe_replace(src_dir, dest)
    shutil.rmtree(work, ignore_errors=True)
    tree_url = f"https://github.com/{repo}/tree/{branch}"
    meta = {
        "type": "github", "repo": repo, "branch": branch,
        "commit": commit, "files": total_files, "url": tree_url,
    }
    if versions:
        meta["version_directories"] = versions
    # Keep legacy `path` key for single-path sources; use `paths` otherwise.
    if "paths" in src:
        meta["paths"] = [{"path": p, "dest": str(d.relative_to(ROOT))}
                         for p, d in entries]
    else:
        meta["path"] = paths[0] if paths else ""
    return meta


def sync_gist(src, token):
    """Clone a public GitHub Gist over HTTPS git to avoid REST API rate limits."""
    gid = src["gist_id"]
    dest = ROOT / src["dest"]
    work = ROOT / f".tmp-{src['name']}"
    if work.exists():
        shutil.rmtree(work)
    url = f"https://gist.github.com/{gid}.git"
    try:
        _run(["git", "clone", "--depth=1", url, str(work)])
        version = _run(["git", "-C", str(work), "rev-parse", "HEAD"]).strip()
        total_files = sum(
            1 for p in work.rglob("*")
            if p.is_file() and ".git" not in p.parts
        )
        if total_files == 0:
            raise RuntimeError(f"gist {gid} has no files")
        safe_replace(work, dest)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return {
        "type": "gist", "gist_id": gid,
        "version": version, "files": total_files,
        "url": f"https://gist.github.com/{gid}",
    }


def discover_version_dirs(names):
    """Include beta and semver-like top-level directories; never execute names."""
    return sorted(n for n in names if n == "beta" or re.fullmatch(
        r"[0-9]+\.[0-9]+\.[0-9]+(?:[-._][A-Za-z0-9._-]+)?", n))


def file_snapshot(src):
    """Hashes by path for reporting adds/changes/deletes, not security checks."""
    roots = ([ROOT / src["dest"]] if "dest" in src else
             [ROOT / item["dest"] for item in src.get("paths", [])])
    files = {}
    for base in roots:
        if base.exists():
            for p in base.rglob("*"):
                if p.is_file():
                    files[str(p.relative_to(ROOT))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return files


def changes(before, after):
    return (sum(k not in before for k in after),
            sum(k in before and before[k] != v for k, v in after.items()),
            sum(k not in after for k in before))


def main():
    token = os.environ.get("GITHUB_TOKEN", "")
    if token:
        print("Using GITHUB_TOKEN for API auth (rate-limit friendly).")
    else:
        print("No GITHUB_TOKEN set; using anonymous access (rate-limited).")
    config = json.loads(SOURCES_FILE.read_text(encoding="utf-8"))
    old_meta = {}
    if META_FILE.exists():
        old_meta = json.loads(META_FILE.read_text(encoding="utf-8"))
    new_meta = {}
    failures = 0
    summary = [f"## 上游同步 {datetime.now(timezone.utc).isoformat()} (UTC)"]
    for src in config["sources"]:
        print(f"\n=== [{src['name']}] type={src['type']} ===")
        before = file_snapshot(src)
        try:
            if src["type"] == "github":
                info = sync_github(src, token)
                print(f"  OK  commit={info['commit'][:12]}  files={info['files']}")
            elif src["type"] == "gist":
                info = sync_gist(src, token)
                print(f"  OK  version={info['version'][:12]}  files={info['files']}")
            else:
                raise ValueError(f"unknown source type: {src['type']}")
            new_meta[src["name"]] = info
            added, modified, deleted = changes(before, file_snapshot(src))
            version = info.get("commit", info.get("version", "unknown"))
            line = f"- {src['name']}: {version}; 新增 {added}, 修改 {modified}, 删除 {deleted}"
            if info.get("version_directories"):
                line += "; 目录: " + ", ".join(info["version_directories"])
            summary.append(line)
        except Exception as exc:  # noqa: BLE001
            if src.get("optional"):
                print(f"  !! OPTIONAL SOURCE FAILED (ignored): {exc}")
                summary.append(f"- {src['name']}: 可选源同步失败（{type(exc).__name__}: {exc}）; 保留旧版本继续")
            else:
                print(f"  !! FAILED: {exc}")
                failures += 1
                summary.append(f"- {src['name']}: 失败（{type(exc).__name__}: {exc}）; 不提交本次同步")
            # Keep prior meta unchanged so a failing source does not spuriously
            # trigger a commit (its dest files are also left untouched).
            new_meta[src["name"]] = old_meta.get(src["name"], {})
    META_FILE.write_text(
        json.dumps(new_meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    text = "\n".join(summary) + "\n"
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(text)
    if failures:
        print(f"\nSync finished with {failures} failure(s).")
        return 1
    print("\nSync finished successfully.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
