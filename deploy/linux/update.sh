#!/bin/sh
# Run from a dedicated master clone, never the live directory.
set -eu
cd "$(dirname "$0")/../.."
if [ "$(git branch --show-current)" != master ]; then
    echo "请在独立的 master 检出目录执行发布" >&2
    exit 1
fi
git diff --quiet HEAD -- || { echo "请先处理已跟踪文件的修改" >&2; exit 1; }
git fetch origin refs/heads/master:refs/remotes/origin/master
git merge --ff-only refs/remotes/origin/master
if [ "$(git rev-parse HEAD)" != "$(git rev-parse refs/remotes/origin/master)" ]; then
    echo "本地包含未发布提交，请核对 origin/master" >&2
    exit 1
fi
exec sudo /usr/bin/python3 deploy/linux/deploy.py "$@"
