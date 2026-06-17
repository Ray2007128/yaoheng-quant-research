"""
storage_manager.py

曜衡投研台 - Railway Volume / 本地 data 目录存储管理器

定位：
1. 只管理运行数据，不管理代码仓库。
2. 默认扫描当前项目目录下的 data/，Railway 上通常对应 /app/data。
3. 保护模拟持仓、每日决策、Alpha、回测、市场状态、组合净值等长期研究资产。
4. 清理短期高频快照、盘中 history、日志、tmp、backup 等低价值占用。
5. 提供“计划清理”和“执行清理”两种模式；默认不删除任何文件。

注意：
- 本模块只做研究模拟系统的数据治理，不涉及实盘交易。
- 所有清理动作默认 dry_run=True，必须显式传 dry_run=False 才会真正删除。
"""

from __future__ import annotations

import fnmatch
import json
import shutil
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


MODULE_VERSION = "1.0.0"

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DATA_DIR = BASE_DIR / "data"

BYTES_IN_MB = 1024 * 1024
BYTES_IN_GB = 1024 * 1024 * 1024


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso_now() -> str:
    return _utc_now().isoformat()


def bytes_to_mb(size_bytes: int) -> float:
    return round(size_bytes / BYTES_IN_MB, 4)


def bytes_to_gb(size_bytes: int) -> float:
    return round(size_bytes / BYTES_IN_GB, 4)


def format_bytes(size_bytes: int) -> str:
    if size_bytes >= BYTES_IN_GB:
        return f"{bytes_to_gb(size_bytes):.2f} GB"
    if size_bytes >= BYTES_IN_MB:
        return f"{bytes_to_mb(size_bytes):.2f} MB"
    if size_bytes >= 1024:
        return f"{size_bytes / 1024:.2f} KB"
    return f"{size_bytes} B"


def _relative_path(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


@dataclass
class RetentionRule:
    """
    单条保留规则。

    match_type:
    - directory_prefix: 匹配相对路径前缀，例如 signal_history/
    - glob: 使用 fnmatch 匹配，例如 **/*.tmp
    - exact: 精确匹配相对路径
    """

    name: str
    description: str
    match_type: str
    pattern: str
    retention_days: Optional[int]
    action: str
    priority: str
    enabled: bool = True

    def matches(self, relative_file_path: str) -> bool:
        normalized = relative_file_path.replace("\\", "/").lstrip("/")
        pattern = self.pattern.replace("\\", "/").lstrip("/")

        if not self.enabled:
            return False

        if self.match_type == "directory_prefix":
            return normalized == pattern.rstrip("/") or normalized.startswith(pattern.rstrip("/") + "/")

        if self.match_type == "glob":
            return fnmatch.fnmatch(normalized, pattern)

        if self.match_type == "exact":
            return normalized == pattern

        return False


@dataclass
class ProtectedPath:
    path: str
    reason: str
    protection_level: str = "high"

    def matches(self, relative_file_path: str) -> bool:
        normalized = relative_file_path.replace("\\", "/").lstrip("/")
        pattern = self.path.replace("\\", "/").lstrip("/").rstrip("/")
        return normalized == pattern or normalized.startswith(pattern + "/")


@dataclass
class FileCandidate:
    path: str
    size_bytes: int
    size_mb: float
    modified_at: str
    age_days: float
    rule_name: str
    action: str
    reason: str
    protected: bool = False


@dataclass
class DirectoryUsage:
    path: str
    size_bytes: int = 0
    size_mb: float = 0.0
    size_gb: float = 0.0
    file_count: int = 0
    directory_count: int = 0
    protected: bool = False


@dataclass
class StorageScanResult:
    ok: bool
    module_version: str
    generated_at: str
    data_dir: str
    data_dir_exists: bool
    total_size_bytes: int
    total_size_mb: float
    total_size_gb: float
    filesystem_total_bytes: Optional[int]
    filesystem_used_bytes: Optional[int]
    filesystem_free_bytes: Optional[int]
    filesystem_used_pct: Optional[float]
    warning_level: str
    warning_message: str
    top_directories: List[DirectoryUsage] = field(default_factory=list)
    cleanup_candidates: List[FileCandidate] = field(default_factory=list)
    protected_paths: List[ProtectedPath] = field(default_factory=list)
    retention_rules: List[RetentionRule] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)


@dataclass
class CleanupResult:
    ok: bool
    module_version: str
    generated_at: str
    data_dir: str
    dry_run: bool
    requested_limit: Optional[int]
    deleted_files: int
    skipped_files: int
    failed_files: int
    deleted_bytes: int
    deleted_mb: float
    candidates: List[FileCandidate] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)


class StorageManager:
    """
    Railway /app/data 存储治理器。

    默认策略：
    - 长期保护：模拟持仓、每日决策、内部 Alpha、回测结果、市场状态、组合净值。
    - 中期保留：日线长期，15m/5m 约 180 天，1m 约 30 天。
    - 短期保留：实时信号快照、盘中 history、系统日志约 7-14 天。
    - 不长期保留：backup、tmp、重复临时 JSON、本地备份。
    """

    def __init__(
        self,
        data_dir: Optional[Path | str] = None,
        warning_threshold_pct: float = 80.0,
        critical_threshold_pct: float = 90.0,
    ) -> None:
        self.data_dir = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
        self.warning_threshold_pct = warning_threshold_pct
        self.critical_threshold_pct = critical_threshold_pct
        self.protected_paths = self._build_protected_paths()
        self.retention_rules = self._build_retention_rules()

    def _build_protected_paths(self) -> List[ProtectedPath]:
        return [
            ProtectedPath("simulated_portfolio", "模拟持仓账本、组合净值和交易复盘属于长期研究资产"),
            ProtectedPath("decisions", "每日决策摘要和决策理由属于长期研究资产"),
            ProtectedPath("alpha_library", "曜衡内部 Alpha 定义和表现属于长期研究资产"),
            ProtectedPath("backtest_results", "回测结果用于评估 Alpha 和组合策略，不应自动删除"),
            ProtectedPath("market_regime", "每日市场状态摘要用于复盘主线和风格切换"),
            ProtectedPath("portfolio_nav", "组合净值曲线是评估系统有效性的核心记录"),
            ProtectedPath("research_notes", "研究结论和人工复盘记录应长期保留"),
        ]

    def _build_retention_rules(self) -> List[RetentionRule]:
        return [
            RetentionRule(
                name="temporary_files",
                description="临时文件不应长期占用 Railway Volume",
                match_type="glob",
                pattern="**/*.tmp",
                retention_days=0,
                action="delete",
                priority="high",
            ),
            RetentionRule(
                name="temporary_python_files",
                description="临时 Python 文件不应长期保留在 data 目录",
                match_type="glob",
                pattern="**/*.tmp.py",
                retention_days=0,
                action="delete",
                priority="high",
            ),
            RetentionRule(
                name="temporary_javascript_files",
                description="临时 JavaScript 文件不应长期保留在 data 目录",
                match_type="glob",
                pattern="**/*.tmp.js",
                retention_days=0,
                action="delete",
                priority="high",
            ),
            RetentionRule(
                name="backup_before_files",
                description="旧 backup_before 文件适合本地保留，不适合长期放 Railway Volume",
                match_type="glob",
                pattern="**/*backup_before*",
                retention_days=1,
                action="delete",
                priority="high",
            ),
            RetentionRule(
                name="local_backups",
                description="本地备份目录不应长期占用 Railway Volume",
                match_type="directory_prefix",
                pattern="local_backups",
                retention_days=1,
                action="delete",
                priority="high",
            ),
            RetentionRule(
                name="signal_history_short_term",
                description="实时信号快照只保留短期明细，长期应保存日摘要",
                match_type="directory_prefix",
                pattern="signal_history",
                retention_days=7,
                action="delete",
                priority="medium",
            ),
            RetentionRule(
                name="realtime_decision_history_short_term",
                description="盘中实时决策 history 高频追加，只保留最近 7 天明细",
                match_type="directory_prefix",
                pattern="realtime_decisions/history",
                retention_days=7,
                action="delete",
                priority="medium",
            ),
            RetentionRule(
                name="runtime_logs_short_term",
                description="系统运行日志只保留最近 14 天",
                match_type="directory_prefix",
                pattern="logs",
                retention_days=14,
                action="delete",
                priority="medium",
            ),
            RetentionRule(
                name="jsonl_runtime_logs_short_term",
                description="散落的 jsonl 运行日志只保留最近 14 天",
                match_type="glob",
                pattern="**/*.jsonl",
                retention_days=14,
                action="delete",
                priority="low",
            ),
            RetentionRule(
                name="one_minute_bars_medium_term",
                description="1 分钟线只保留最近 30 天，长期研究应使用聚合线和日线",
                match_type="directory_prefix",
                pattern="history_bars/1Min",
                retention_days=30,
                action="delete",
                priority="medium",
            ),
            RetentionRule(
                name="one_minute_bars_alt_medium_term",
                description="兼容 raw_bars/1Min 目录命名",
                match_type="directory_prefix",
                pattern="raw_bars/1Min",
                retention_days=30,
                action="delete",
                priority="medium",
            ),
            RetentionRule(
                name="five_minute_bars_medium_term",
                description="5 分钟聚合线保留约 180 天",
                match_type="directory_prefix",
                pattern="history_bars/5Min",
                retention_days=180,
                action="delete",
                priority="low",
            ),
            RetentionRule(
                name="fifteen_minute_bars_medium_term",
                description="15 分钟聚合线保留约 180 天",
                match_type="directory_prefix",
                pattern="history_bars/15Min",
                retention_days=180,
                action="delete",
                priority="low",
            ),
        ]

    def scan(self, max_candidates: int = 200) -> StorageScanResult:
        errors: List[str] = []
        data_dir_exists = self.data_dir.exists()

        filesystem_total: Optional[int] = None
        filesystem_used: Optional[int] = None
        filesystem_free: Optional[int] = None
        filesystem_used_pct: Optional[float] = None

        if data_dir_exists:
            try:
                usage = shutil.disk_usage(self.data_dir)
                filesystem_total = usage.total
                filesystem_used = usage.used
                filesystem_free = usage.free
                if usage.total > 0:
                    filesystem_used_pct = round(usage.used / usage.total * 100, 2)
            except OSError as exc:
                errors.append(f"读取磁盘使用率失败: {exc}")

        total_size, _, _ = self._calculate_tree_usage(self.data_dir, errors)
        top_directories = self._scan_top_directories(errors)
        cleanup_candidates = self.find_cleanup_candidates(limit=max_candidates, errors=errors)
        warning_level, warning_message = self._build_warning(filesystem_used_pct)

        return StorageScanResult(
            ok=len(errors) == 0,
            module_version=MODULE_VERSION,
            generated_at=_iso_now(),
            data_dir=str(self.data_dir),
            data_dir_exists=data_dir_exists,
            total_size_bytes=total_size,
            total_size_mb=bytes_to_mb(total_size),
            total_size_gb=bytes_to_gb(total_size),
            filesystem_total_bytes=filesystem_total,
            filesystem_used_bytes=filesystem_used,
            filesystem_free_bytes=filesystem_free,
            filesystem_used_pct=filesystem_used_pct,
            warning_level=warning_level,
            warning_message=warning_message,
            top_directories=top_directories,
            cleanup_candidates=cleanup_candidates,
            protected_paths=self.protected_paths,
            retention_rules=self.retention_rules,
            errors=errors,
        )

    def _calculate_tree_usage(self, root: Path, errors: List[str]) -> Tuple[int, int, int]:
        if not root.exists():
            return 0, 0, 0

        total_size = 0
        file_count = 0
        directory_count = 0

        try:
            for path in root.rglob("*"):
                try:
                    if path.is_file():
                        total_size += path.stat().st_size
                        file_count += 1
                    elif path.is_dir():
                        directory_count += 1
                except OSError as exc:
                    errors.append(f"读取文件大小失败: {path} - {exc}")
        except OSError as exc:
            errors.append(f"扫描目录失败: {root} - {exc}")

        return total_size, file_count, directory_count

    def _scan_top_directories(self, errors: List[str], depth: int = 2, limit: int = 30) -> List[DirectoryUsage]:
        if not self.data_dir.exists():
            return []

        directory_map: Dict[str, DirectoryUsage] = {}

        try:
            for path in self.data_dir.rglob("*"):
                try:
                    relative = Path(_relative_path(path, self.data_dir))
                    parts = relative.parts

                    if not parts:
                        continue

                    max_depth = min(len(parts), depth)
                    size = path.stat().st_size if path.is_file() else 0

                    for i in range(1, max_depth + 1):
                        directory_key = "/".join(parts[:i])
                        usage = directory_map.setdefault(
                            directory_key,
                            DirectoryUsage(
                                path=directory_key,
                                protected=self._is_protected(directory_key),
                            ),
                        )

                        if path.is_file():
                            usage.size_bytes += size
                            usage.file_count += 1
                        elif i == len(parts):
                            usage.directory_count += 1

                except OSError as exc:
                    errors.append(f"统计目录占用失败: {path} - {exc}")

        except OSError as exc:
            errors.append(f"扫描 top directories 失败: {exc}")

        directories = list(directory_map.values())
        for item in directories:
            item.size_mb = bytes_to_mb(item.size_bytes)
            item.size_gb = bytes_to_gb(item.size_bytes)

        directories.sort(key=lambda item: item.size_bytes, reverse=True)
        return directories[:limit]

    def _build_warning(self, filesystem_used_pct: Optional[float]) -> Tuple[str, str]:
        if filesystem_used_pct is None:
            return "unknown", "无法读取文件系统使用率"

        if filesystem_used_pct >= self.critical_threshold_pct:
            return (
                "critical",
                f"磁盘使用率 {filesystem_used_pct}% 已超过 {self.critical_threshold_pct}%；建议暂停高频落盘并清理旧快照",
            )

        if filesystem_used_pct >= self.warning_threshold_pct:
            return (
                "warning",
                f"磁盘使用率 {filesystem_used_pct}% 已超过 {self.warning_threshold_pct}%；建议清理短期快照和旧日志",
            )

        return "normal", f"磁盘使用率 {filesystem_used_pct}% 处于可接受范围"

    def find_cleanup_candidates(
        self,
        limit: int = 200,
        errors: Optional[List[str]] = None,
    ) -> List[FileCandidate]:
        errors = errors if errors is not None else []

        if not self.data_dir.exists():
            return []

        candidates: List[FileCandidate] = []
        now = _utc_now()

        try:
            for path in self.data_dir.rglob("*"):
                if not path.is_file():
                    continue

                try:
                    relative = _relative_path(path, self.data_dir).replace("\\", "/")
                    stat = path.stat()
                    modified_at = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
                    age_days = (now - modified_at).total_seconds() / 86400

                    if self._is_protected(relative):
                        continue

                    matched_rule = self._match_rule(relative)
                    if matched_rule is None:
                        continue

                    if matched_rule.retention_days is not None and age_days < matched_rule.retention_days:
                        continue

                    candidates.append(
                        FileCandidate(
                            path=relative,
                            size_bytes=stat.st_size,
                            size_mb=bytes_to_mb(stat.st_size),
                            modified_at=modified_at.isoformat(),
                            age_days=round(age_days, 2),
                            rule_name=matched_rule.name,
                            action=matched_rule.action,
                            reason=matched_rule.description,
                            protected=False,
                        )
                    )

                except OSError as exc:
                    errors.append(f"检查清理候选失败: {path} - {exc}")

        except OSError as exc:
            errors.append(f"扫描清理候选失败: {exc}")

        candidates.sort(key=lambda item: (self._priority_rank(item.rule_name), item.size_bytes), reverse=True)
        return candidates[:limit]

    def cleanup(
        self,
        dry_run: bool = True,
        limit: Optional[int] = None,
    ) -> CleanupResult:
        errors: List[str] = []
        candidates = self.find_cleanup_candidates(limit=limit or 5000, errors=errors)

        if limit is not None:
            candidates = candidates[:limit]

        deleted_files = 0
        skipped_files = 0
        failed_files = 0
        deleted_bytes = 0

        for candidate in candidates:
            if candidate.protected:
                skipped_files += 1
                continue

            target = self.data_dir / candidate.path

            if not target.exists():
                skipped_files += 1
                continue

            if dry_run:
                skipped_files += 1
                continue

            try:
                size = target.stat().st_size
                target.unlink()
                deleted_files += 1
                deleted_bytes += size
            except OSError as exc:
                failed_files += 1
                errors.append(f"删除失败: {candidate.path} - {exc}")

        if not dry_run:
            self._remove_empty_directories(errors)

        return CleanupResult(
            ok=failed_files == 0 and len(errors) == 0,
            module_version=MODULE_VERSION,
            generated_at=_iso_now(),
            data_dir=str(self.data_dir),
            dry_run=dry_run,
            requested_limit=limit,
            deleted_files=deleted_files,
            skipped_files=skipped_files,
            failed_files=failed_files,
            deleted_bytes=deleted_bytes,
            deleted_mb=bytes_to_mb(deleted_bytes),
            candidates=candidates,
            errors=errors,
        )

    def _remove_empty_directories(self, errors: List[str]) -> None:
        if not self.data_dir.exists():
            return

        directories = [path for path in self.data_dir.rglob("*") if path.is_dir()]
        directories.sort(key=lambda path: len(path.parts), reverse=True)

        for directory in directories:
            if self._is_protected(_relative_path(directory, self.data_dir)):
                continue

            try:
                directory.rmdir()
            except OSError:
                pass
            except Exception as exc:
                errors.append(f"删除空目录失败: {directory} - {exc}")

    def _match_rule(self, relative_file_path: str) -> Optional[RetentionRule]:
        for rule in self.retention_rules:
            if rule.matches(relative_file_path):
                return rule
        return None

    def _is_protected(self, relative_file_path: str) -> bool:
        return any(item.matches(relative_file_path) for item in self.protected_paths)

    def _priority_rank(self, rule_name: str) -> int:
        rule = next((item for item in self.retention_rules if item.name == rule_name), None)
        if rule is None:
            return 0

        if rule.priority == "high":
            return 3
        if rule.priority == "medium":
            return 2
        if rule.priority == "low":
            return 1
        return 0

    def build_status_payload(self) -> Dict[str, Any]:
        scan = self.scan(max_candidates=50)
        return to_jsonable(scan)

    def write_status_file(self, status_path: Optional[Path | str] = None) -> Dict[str, Any]:
        payload = self.build_status_payload()
        target = Path(status_path) if status_path else self.data_dir / "storage_status.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return payload


def to_jsonable(value: Any) -> Any:
    if isinstance(value, list):
        return [to_jsonable(item) for item in value]

    if isinstance(value, dict):
        return {str(key): to_jsonable(item) for key, item in value.items()}

    if hasattr(value, "__dataclass_fields__"):
        return to_jsonable(asdict(value))

    if isinstance(value, Path):
        return str(value)

    return value


_default_manager: Optional[StorageManager] = None


def get_storage_manager() -> StorageManager:
    global _default_manager
    if _default_manager is None:
        _default_manager = StorageManager()
    return _default_manager


def get_storage_status(max_candidates: int = 50) -> Dict[str, Any]:
    manager = get_storage_manager()
    return to_jsonable(manager.scan(max_candidates=max_candidates))


def get_cleanup_plan(max_candidates: int = 200) -> Dict[str, Any]:
    manager = get_storage_manager()
    candidates = manager.find_cleanup_candidates(limit=max_candidates)
    return {
        "ok": True,
        "module_version": MODULE_VERSION,
        "generated_at": _iso_now(),
        "data_dir": str(manager.data_dir),
        "dry_run": True,
        "candidate_count": len(candidates),
        "candidate_total_bytes": sum(item.size_bytes for item in candidates),
        "candidate_total_mb": bytes_to_mb(sum(item.size_bytes for item in candidates)),
        "candidates": to_jsonable(candidates),
    }


def run_cleanup(dry_run: bool = True, limit: Optional[int] = None) -> Dict[str, Any]:
    manager = get_storage_manager()
    return to_jsonable(manager.cleanup(dry_run=dry_run, limit=limit))


def write_storage_status_file() -> Dict[str, Any]:
    manager = get_storage_manager()
    return manager.write_status_file()


if __name__ == "__main__":
    manager = StorageManager()
    status = manager.scan(max_candidates=100)
    print(json.dumps(to_jsonable(status), ensure_ascii=False, indent=2))
