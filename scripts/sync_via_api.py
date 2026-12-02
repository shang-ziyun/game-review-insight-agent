"""用 GitHub API 推送本地 commit（绕开 github.com 的 git 端口被墙）。

逐文件建 blob -> 建 tree -> 建 commit -> 移动 ref，
效果与 git push 一致，且在 GitHub 上会留下同一条 commit 记录。
"""
import base64
import json
import os
import pathlib
import subprocess
import sys
import urllib.request

TOKEN = os.environ["GH_TOKEN"]
REPO = "shang-ziyun/game-review-insight-agent"
API = f"https://api.github.com/repos/{REPO}"
ROOT = pathlib.Path(__file__).resolve().parent.parent
PARENT = sys.argv[1] if len(sys.argv) > 1 else "d1c2d6d"   # 远程当前 HEAD（短 sha）
LOCAL_BASE = sys.argv[2] if len(sys.argv) > 2 else PARENT  # 本地对应的提交（用于算 diff）


def call(method, url, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Authorization": f"token {TOKEN}",
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "User-Agent": "resume-sync",
        },
        method=method,
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode())


def changed_files():
    out = subprocess.run(
        ["git", "diff", "--name-status", f"{LOCAL_BASE}..HEAD"],
        cwd=ROOT, capture_output=True, text=True, check=True,
    ).stdout
    pairs = []
    for line in out.splitlines():
        if line.strip():
            status, path = line.split("\t", 1)
            pairs.append((status.strip(), path.strip()))
    return pairs


def main():
    files = changed_files()
    print("待同步：", [f"{st} {p}" for st, p in files])

    parent = call("GET", f"{API}/commits/{PARENT}")
    base_tree = parent["commit"]["tree"]["sha"]
    message = sys.argv[3] if len(sys.argv) > 3 else subprocess.run(
        ["git", "log", "-1", "--pretty=%B"], cwd=ROOT,
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    print("父提交：", parent["sha"][:7], "| 提交信息：", message.splitlines()[0])

    tree_entries = []
    for status, rel in files:
        if status.startswith("D") or not (ROOT / rel).exists():
            tree_entries.append({"path": rel, "mode": "100644", "type": "blob", "sha": None})
            print(f"  delete          {rel}")
            continue
        raw = (ROOT / rel).read_bytes()
        blob = call("POST", f"{API}/git/blobs", {
            "content": base64.b64encode(raw).decode(),
            "encoding": "base64",
        })
        tree_entries.append({"path": rel, "mode": "100644", "type": "blob", "sha": blob["sha"]})
        print(f"  blob {blob['sha'][:7]} {rel} ({len(raw)} B)")

    tree = call("POST", f"{API}/git/trees", {"base_tree": base_tree, "tree": tree_entries})
    commit = call("POST", f"{API}/git/commits", {
        "message": message,
        "tree": tree["sha"],
        "parents": [parent["sha"]],
    })
    print("新 commit：", commit["sha"][:7])
    call("PATCH", f"{API}/git/refs/heads/main", {"sha": commit["sha"], "force": False})
    print("ref 已更新 ->", commit["html_url"])


if __name__ == "__main__":
    sys.exit(main())
