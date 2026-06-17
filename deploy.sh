#!/bin/bash

# ============================================================
# 曜衡 AI 投研台
# 本地一键上传与 Railway 自动部署脚本
#
# 使用方式：
# ./deploy.sh "本次修改说明"
#
# 功能：
# 1. 检查当前目录是否为 Git 仓库
# 2. 自动清理常见文本文件的行尾空格和文件末尾多余空行
# 3. 检查是否存在修改
# 4. 检查是否错误追踪 .env
# 5. 扫描源码中的疑似明文凭证
# 6. 自动排除本地备份和临时文件
# 7. 展示待提交文件
# 8. 二次确认后 git add / commit / push
#
# 注意：
# - 本脚本只负责上传 GitHub。
# - Railway 是否自动部署取决于 Railway 项目设置。
# - 如果 git push 因网络失败，commit 可能已经成功，只需稍后单独 git push origin main。
# ============================================================

set -euo pipefail


echo "============================================================"
echo "曜衡 AI 投研台：准备上传 GitHub"
echo "============================================================"


# ------------------------------------------------------------
# 检查当前目录是否为 Git 仓库
# ------------------------------------------------------------

if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    echo "错误：当前目录不是 Git 仓库。"
    echo "请先进入玄枢目录后再执行脚本。"
    exit 1
fi


# ------------------------------------------------------------
# 自动清理常见格式问题
#
# 目的：
# - 避免 HTML / CSS / JS / Python 文件因 trailing whitespace
#   或文件末尾多余空行反复被 git diff --check 拦截。
#
# 行为：
# - 只处理常见文本源码文件。
# - 跳过 .git / data / venv / __pycache__ 等目录。
# - 跳过 .env、备份文件、临时文件。
# - 删除每一行末尾空格和 tab。
# - 文件末尾统一保留一个换行。
# ------------------------------------------------------------

echo
echo "正在自动清理常见文本格式问题……"

python3 - <<'PY'
from pathlib import Path


ROOT = Path(".")

EXCLUDED_DIRS = {
    ".git",
    ".venv",
    "venv",
    "env",
    "data",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
}

TEXT_SUFFIXES = {
    ".py",
    ".js",
    ".html",
    ".css",
    ".sh",
    ".json",
    ".txt",
    ".yaml",
    ".yml",
    ".toml",
    ".ini",
    ".cfg",
    ".md",
}

SKIP_NAME_PARTS = [
    ".backup_before_",
]

SKIP_SUFFIXES = {
    ".bak",
    ".tmp",
}


def should_skip(path: Path) -> bool:
    if any(part in EXCLUDED_DIRS for part in path.parts):
        return True

    if path.name.startswith(".env") and path.name != ".env.example":
        return True

    if any(marker in path.name for marker in SKIP_NAME_PARTS):
        return True

    if path.suffix.lower() in SKIP_SUFFIXES:
        return True

    if path.suffix.lower() not in TEXT_SUFFIXES:
        return True

    return False


changed = []

for path in ROOT.rglob("*"):
    if not path.is_file():
        continue

    if should_skip(path):
        continue

    try:
        original = path.read_text(encoding="utf-8")
    except Exception:
        continue

    cleaned = "\n".join(line.rstrip() for line in original.splitlines()) + "\n"

    if cleaned != original:
        path.write_text(cleaned, encoding="utf-8")
        changed.append(str(path))


if changed:
    print("已自动清理以下文件：")
    for item in changed:
        print(f"- {item}")
else:
    print("未发现需要自动清理的文本格式问题。")
PY


# ------------------------------------------------------------
# 检查是否存在尚未提交的修改
# ------------------------------------------------------------

if [ -z "$(git status --porcelain)" ]; then
    echo
    echo "当前没有需要上传的新修改。"
    exit 0
fi


echo
echo "本次检测到以下修改："
echo "------------------------------------------------------------"

git status --short

echo "------------------------------------------------------------"
echo


# ------------------------------------------------------------
# 检查是否错误追踪 .env
#
# .env.example 可以上传。
# 其他 .env 文件严禁被 Git 跟踪。
# ------------------------------------------------------------

TRACKED_ENV_FILES="$(
    git ls-files \
    | grep -E '(^|/)\.env($|\.)' \
    | grep -vE '(^|/)\.env\.example$' \
    || true
)"

if [ -n "$TRACKED_ENV_FILES" ]; then
    echo "错误：发现被 Git 跟踪的敏感环境变量文件："
    echo
    echo "$TRACKED_ENV_FILES"
    echo
    echo "请先将这些文件移出 Git 跟踪范围。"
    echo "不要继续上传。"
    exit 1
fi


# ------------------------------------------------------------
# 扫描源码中的疑似明文凭证
#
# 只提示文件、行号和字段名称。
# 不会在终端中回显疑似密码内容。
# ------------------------------------------------------------

echo "正在扫描源码中的疑似明文凭证……"

python3 - <<'PY'
import pathlib
import re
import sys


ROOT = pathlib.Path(".")

EXCLUDED_DIRS = {
    ".git",
    ".venv",
    "venv",
    "env",
    "data",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
}

SCANNED_SUFFIXES = {
    ".py",
    ".js",
    ".html",
    ".css",
    ".sh",
    ".json",
    ".txt",
    ".yaml",
    ".yml",
    ".toml",
    ".ini",
    ".cfg",
    ".md",
}

SAFE_MARKERS = {
    "",
    "YOUR_USERNAME",
    "YOUR_PASSWORD",
    "YOUR_API_KEY",
    "YOUR_SECRET_KEY",
    "YOUR_TOKEN",
    "CHANGE_ME",
    "PLACEHOLDER",
    "EXAMPLE",
    "在这里填写你的 Brain 邮箱",
    "在这里填写你的 Brain 密码",
    "在这里填写你的 API Key ID",
    "在这里填写你的 Secret Key",
}

SAFE_KEY_NAMES = {
    "ADMIN_TOKEN_STORAGE_KEY",
}

PATTERN = re.compile(
    r"""(?ix)
    \b
    (?P<key>
        [A-Za-z0-9_]*
        (?:
            password
            |
            passwd
            |
            secret
            |
            token
            |
            api[_-]?key
            |
            username
        )
        [A-Za-z0-9_]*
    )
    \s*
    [:=]
    \s*
    (?P<quote>["'])
    (?P<value>[^"']{4,})
    (?P=quote)
    """
)


def should_skip(path: pathlib.Path) -> bool:
    if any(part in EXCLUDED_DIRS for part in path.parts):
        return True

    if path.name.startswith(".env") and path.name != ".env.example":
        return True

    if ".backup_before_" in path.name:
        return True

    if path.suffix.lower() in {".bak", ".tmp"}:
        return True

    return False


findings = []

for path in ROOT.rglob("*"):
    if not path.is_file():
        continue

    if should_skip(path):
        continue

    if path.suffix.lower() not in SCANNED_SUFFIXES:
        continue

    try:
        text = path.read_text(encoding="utf-8")
    except Exception:
        continue

    for line_number, line in enumerate(text.splitlines(), start=1):
        for match in PATTERN.finditer(line):
            key = match.group("key").strip()
            normalized_key = key.upper()

            if normalized_key in SAFE_KEY_NAMES:
                continue

            value = match.group("value").strip()
            normalized = value.strip().upper()

            if normalized in SAFE_MARKERS:
                continue

            if (
                normalized.startswith("YOUR_")
                or "PLACEHOLDER" in normalized
                or "CHANGE_ME" in normalized
                or "EXAMPLE" in normalized
                or "在这里填写" in value
            ):
                continue

            findings.append((str(path), line_number, key))


if findings:
    print()
    print("错误：发现疑似写入源码的明文凭证。")
    print("请检查以下位置，不要继续上传：")
    print()

    for path, line_number, key in findings:
        print(f"- {path}:{line_number} 字段={key}")

    print()
    print("处理完成后重新运行 deploy.sh。")
    sys.exit(1)


print("源码敏感信息扫描通过。")
PY


# ------------------------------------------------------------
# 确定 commit message
# ------------------------------------------------------------

COMMIT_MESSAGE="${1:-}"

if [ -z "$COMMIT_MESSAGE" ]; then
    COMMIT_MESSAGE="Update Yaoheng quant research platform"
fi


echo
echo "提交说明："
echo "$COMMIT_MESSAGE"
echo


# ------------------------------------------------------------
# 第一次确认
# ------------------------------------------------------------

read -r -p "确认将当前修改加入暂存区吗？输入 y 继续：" CONFIRM_ADD

if [ "$CONFIRM_ADD" != "y" ] && [ "$CONFIRM_ADD" != "Y" ]; then
    echo "已取消上传。"
    exit 0
fi


# ------------------------------------------------------------
# 加入暂存区
#
# 排除本地补丁备份和临时文件，避免误上传。
# ------------------------------------------------------------

echo
echo "正在执行 git add，并排除本地备份和临时文件"

git add -A -- . \
    ':!*.backup_before_*' \
    ':!**/*.backup_before_*' \
    ':!*.bak' \
    ':!**/*.bak' \
    ':!*.tmp' \
    ':!**/*.tmp'


# ------------------------------------------------------------
# 展示暂存区
# ------------------------------------------------------------

echo
echo "即将提交以下文件："
echo "------------------------------------------------------------"

git diff --cached --name-status

echo "------------------------------------------------------------"
echo


# ------------------------------------------------------------
# 检查暂存区是否意外包含本地备份或临时文件
# ------------------------------------------------------------

STAGED_LOCAL_ONLY_FILES="$(
    git diff --cached --name-only \
    | grep -E '(^|/).*(\.backup_before_|\.bak$|\.tmp$)' \
    || true
)"

if [ -n "$STAGED_LOCAL_ONLY_FILES" ]; then
    echo "错误：暂存区中发现本地备份或临时文件："
    echo
    echo "$STAGED_LOCAL_ONLY_FILES"
    echo
    echo "请先运行 git reset，再检查文件状态。"
    echo "不要继续上传。"
    exit 1
fi


# ------------------------------------------------------------
# 检查暂存区格式问题
# ------------------------------------------------------------

if ! git diff --cached --check; then
    echo
    echo "错误：暂存区存在格式问题。"
    echo "自动清理未能覆盖该问题，请手动修复后重新执行 deploy.sh。"
    exit 1
fi


# ------------------------------------------------------------
# 第二次确认
# ------------------------------------------------------------

read -r -p "确认提交并推送到 GitHub，触发 Railway 自动部署吗？输入 y 继续：" CONFIRM_PUSH

if [ "$CONFIRM_PUSH" != "y" ] && [ "$CONFIRM_PUSH" != "Y" ]; then
    echo "已取消提交。"
    echo "文件仍保留在暂存区。"
    echo "如需撤销暂存，可运行：git reset"
    exit 0
fi


# ------------------------------------------------------------
# 提交并上传
# ------------------------------------------------------------

echo
echo "正在创建 commit"

git commit -m "$COMMIT_MESSAGE"


echo
echo "正在推送到 GitHub"

if ! git push; then
    echo
    echo "错误：commit 已创建，但推送 GitHub 失败。"
    echo "这通常是网络、代理或 GitHub 连接问题，不代表代码提交失败。"
    echo
    echo "请稍后或切换网络后运行："
    echo "git push origin main"
    echo
    exit 1
fi


echo
echo "============================================================"
echo "上传成功。"
echo "Railway 将自动检测 GitHub 更新并重新部署。"
echo "等待 Railway 显示 Online 后，刷新网页即可查看新版本。"
echo "============================================================"
