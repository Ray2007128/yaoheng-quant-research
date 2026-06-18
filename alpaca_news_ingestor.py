"""
曜衡投研台：Alpaca News 资讯读取模块

用途：
1. 直接从 Alpaca News API 读取美股资讯。
2. 支持按股票池批量读取最近新闻。
3. 对新闻做标准化、去重、时间过滤和轻量落盘。
4. 给后续 event_scoring_engine.py 提供稳定输入。
5. 当前仅用于研究模拟，不构成任何真实交易建议。

设计原则：
- 本文件只负责“读取资讯”和“整理资讯”，不做最终投资判断。
- 事件打分、衰减、行业映射由 event_scoring_engine.py 处理。
- 本文件不在 import 时自动请求网络，避免导致 Railway 启动失败。
"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

import requests
from dotenv import load_dotenv


MODULE_VERSION = "1.0.0"
RESEARCH_MODE = "simulation_only"

BASE_DIR = Path(__file__).resolve().parent
ENV_FILE = BASE_DIR / ".env"

DATA_DIR = BASE_DIR / "data"
NEWS_DIR = DATA_DIR / "alpaca_news"
LATEST_NEWS_FILE = NEWS_DIR / "latest.json"
STATUS_FILE = NEWS_DIR / "status.json"


load_dotenv(dotenv_path=ENV_FILE)


# ============================================================
# 环境变量
# ============================================================

def env_first(names: List[str], default: str = "") -> str:
    for name in names:
        value = os.getenv(name, "").strip()

        if value:
            return value

    return default


ALPACA_API_KEY = env_first(
    [
        "ALPACA_API_KEY",
        "ALPACA_API_KEY_ID",
        "APCA_API_KEY_ID",
        "APCA_API_KEY",
    ]
)

ALPACA_SECRET_KEY = env_first(
    [
        "ALPACA_SECRET_KEY",
        "ALPACA_API_SECRET",
        "APCA_API_SECRET_KEY",
        "APCA_API_SECRET",
    ]
)

ALPACA_NEWS_URL = env_first(
    [
        "ALPACA_NEWS_URL",
        "APCA_NEWS_URL",
    ],
    default="https://data.alpaca.markets/v1beta1/news",
)

DEFAULT_LOOKBACK_DAYS = int(
    env_first(
        [
            "ALPACA_NEWS_LOOKBACK_DAYS",
        ],
        default="7",
    )
)

DEFAULT_NEWS_LIMIT = int(
    env_first(
        [
            "ALPACA_NEWS_LIMIT",
        ],
        default="50",
    )
)

MAX_SYMBOLS_PER_REQUEST = int(
    env_first(
        [
            "ALPACA_NEWS_MAX_SYMBOLS_PER_REQUEST",
        ],
        default="50",
    )
)

REQUEST_TIMEOUT_SECONDS = int(
    env_first(
        [
            "ALPACA_NEWS_TIMEOUT_SECONDS",
        ],
        default="20",
    )
)


# ============================================================
# 状态
# ============================================================

_runtime_state: Dict[str, Any] = {
    "module": "alpaca_news_ingestor",
    "module_version": MODULE_VERSION,
    "research_mode": RESEARCH_MODE,
    "configured": False,
    "run_count": 0,
    "success_count": 0,
    "failure_count": 0,
    "last_started_at": "--",
    "last_success_at": "--",
    "last_failure_at": "--",
    "last_duration_ms": None,
    "last_message": "尚未运行",
    "last_error": "",
    "latest_news_count": 0,
    "latest_symbol_count": 0,
}


# ============================================================
# 基础工具
# ============================================================

def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_iso() -> str:
    return utc_now().isoformat().replace("+00:00", "Z")


def parse_datetime(value: Any) -> Optional[datetime]:
    if value in [None, "", "--"]:
        return None

    text = str(value).strip()

    try:
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"

        parsed = datetime.fromisoformat(text)

        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)

        return parsed.astimezone(timezone.utc)

    except Exception:
        return None


def datetime_to_api_text(value: datetime) -> str:
    clean_value = value.astimezone(timezone.utc)
    return clean_value.isoformat().replace("+00:00", "Z")


def safe_int(value: Any, default: int = 0) -> int:
    try:
        if value in [None, "", "--"]:
            return default

        return int(value)

    except Exception:
        return default


def normalize_symbol(value: Any) -> str:
    return str(value or "").strip().upper()


def normalize_symbols(symbols: Optional[Iterable[Any]]) -> List[str]:
    seen: Set[str] = set()
    output: List[str] = []

    for item in symbols or []:
        symbol = normalize_symbol(item)

        if not symbol:
            continue

        if symbol in seen:
            continue

        seen.add(symbol)
        output.append(symbol)

    return output


def chunk_list(values: List[str], chunk_size: int) -> List[List[str]]:
    size = max(1, int(chunk_size or 1))
    return [
        values[index:index + size]
        for index in range(0, len(values), size)
    ]


def ensure_news_dir() -> None:
    NEWS_DIR.mkdir(parents=True, exist_ok=True)


def safe_json_write(path: Path, payload: Any) -> None:
    ensure_news_dir()

    temporary_path = path.with_suffix(path.suffix + ".tmp")

    with temporary_path.open("w", encoding="utf-8") as file:
        json.dump(payload, file, ensure_ascii=False, indent=2)

    temporary_path.replace(path)


def safe_json_read(path: Path, default: Any) -> Any:
    if not path.exists():
        return default

    try:
        with path.open("r", encoding="utf-8") as file:
            return json.load(file)

    except Exception:
        return default


def update_status(**kwargs: Any) -> None:
    _runtime_state.update(kwargs)

    try:
        safe_json_write(STATUS_FILE, _runtime_state)

    except Exception:
        pass


def credentials_ready() -> bool:
    return bool(ALPACA_API_KEY and ALPACA_SECRET_KEY)


def auth_headers() -> Dict[str, str]:
    return {
        "APCA-API-KEY-ID": ALPACA_API_KEY,
        "APCA-API-SECRET-KEY": ALPACA_SECRET_KEY,
        "Accept": "application/json",
    }


# ============================================================
# 新闻标准化
# ============================================================

def first_present(payload: Dict[str, Any], keys: List[str], default: Any = None) -> Any:
    if not isinstance(payload, dict):
        return default

    for key in keys:
        value = payload.get(key)

        if value not in [None, "", "--"]:
            return value

    return default


def normalize_news_symbols(raw_symbols: Any) -> List[str]:
    if isinstance(raw_symbols, list):
        return normalize_symbols(raw_symbols)

    if isinstance(raw_symbols, str):
        return normalize_symbols(
            [
                item.strip()
                for item in raw_symbols.split(",")
            ]
        )

    return []


def build_news_id(item: Dict[str, Any]) -> str:
    direct_id = first_present(
        item,
        [
            "id",
            "news_id",
            "uuid",
        ],
        default="",
    )

    if direct_id:
        return str(direct_id)

    headline = str(
        first_present(
            item,
            [
                "headline",
                "title",
            ],
            default="",
        )
    ).strip()

    url = str(
        first_present(
            item,
            [
                "url",
                "article_url",
            ],
            default="",
        )
    ).strip()

    created_at = str(
        first_present(
            item,
            [
                "created_at",
                "updated_at",
                "published_at",
            ],
            default="",
        )
    ).strip()

    return f"{created_at}|{headline}|{url}"


def normalize_news_item(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if not isinstance(item, dict):
        return None

    news_id = build_news_id(item)

    headline = str(
        first_present(
            item,
            [
                "headline",
                "title",
            ],
            default="",
        )
    ).strip()

    summary = str(
        first_present(
            item,
            [
                "summary",
                "content",
                "description",
            ],
            default="",
        )
    ).strip()

    url = str(
        first_present(
            item,
            [
                "url",
                "article_url",
            ],
            default="",
        )
    ).strip()

    source = str(
        first_present(
            item,
            [
                "source",
                "author",
            ],
            default="Alpaca News",
        )
    ).strip()

    published_at = first_present(
        item,
        [
            "created_at",
            "published_at",
            "updated_at",
            "timestamp",
        ],
        default="--",
    )

    published_dt = parse_datetime(published_at)

    symbols = normalize_news_symbols(
        first_present(
            item,
            [
                "symbols",
                "tickers",
                "related_symbols",
            ],
            default=[],
        )
    )

    if not headline and not summary:
        return None

    return {
        "news_id": news_id,
        "headline": headline,
        "summary": summary,
        "content": summary or headline,
        "url": url,
        "source": source,
        "published_at": (
            datetime_to_api_text(published_dt)
            if published_dt
            else str(published_at or "--")
        ),
        "symbols": symbols,
        "raw": item,
    }


def dedupe_news_items(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen: Set[str] = set()
    output: List[Dict[str, Any]] = []

    for item in rows:
        news_id = str(item.get("news_id") or "").strip()

        if not news_id:
            continue

        if news_id in seen:
            continue

        seen.add(news_id)
        output.append(item)

    output.sort(
        key=lambda item: str(item.get("published_at") or ""),
        reverse=True,
    )

    return output


# ============================================================
# Alpaca News 请求
# ============================================================

def build_news_params(
    symbols: List[str],
    start: datetime,
    end: datetime,
    limit: int,
    page_token: str = "",
) -> Dict[str, Any]:
    params: Dict[str, Any] = {
        "start": datetime_to_api_text(start),
        "end": datetime_to_api_text(end),
        "limit": max(1, min(int(limit or DEFAULT_NEWS_LIMIT), 50)),
        "sort": "desc",
    }

    if symbols:
        params["symbols"] = ",".join(symbols)

    if page_token:
        params["page_token"] = page_token

    return params


def extract_news_rows_from_response(payload: Any) -> Tuple[List[Dict[str, Any]], str]:
    if not isinstance(payload, dict):
        return [], ""

    rows = payload.get("news")

    if not isinstance(rows, list):
        rows = payload.get("articles")

    if not isinstance(rows, list):
        rows = payload.get("data")

    if not isinstance(rows, list):
        rows = []

    next_page_token = str(
        payload.get("next_page_token")
        or payload.get("next_token")
        or ""
    )

    normalized_rows = []

    for item in rows:
        normalized = normalize_news_item(item)

        if normalized:
            normalized_rows.append(normalized)

    return normalized_rows, next_page_token


def fetch_alpaca_news_once(
    symbols: List[str],
    start: datetime,
    end: datetime,
    limit: int,
    page_token: str = "",
) -> Dict[str, Any]:
    if not credentials_ready():
        return {
            "ok": False,
            "message": "Alpaca News 凭证未配置",
            "detail": "请在 .env 或 Railway Variables 中配置 ALPACA_API_KEY / ALPACA_SECRET_KEY，或兼容的 APCA_API_KEY_ID / APCA_API_SECRET_KEY。",
            "rows": [],
            "next_page_token": "",
        }

    params = build_news_params(
        symbols=symbols,
        start=start,
        end=end,
        limit=limit,
        page_token=page_token,
    )

    try:
        response = requests.get(
            ALPACA_NEWS_URL,
            headers=auth_headers(),
            params=params,
            timeout=REQUEST_TIMEOUT_SECONDS,
        )

        try:
            payload = response.json()

        except Exception:
            payload = {
                "raw_text": response.text[:1000],
            }

        if response.status_code != 200:
            return {
                "ok": False,
                "status_code": response.status_code,
                "message": f"Alpaca News 请求失败，状态码 {response.status_code}",
                "detail": payload,
                "rows": [],
                "next_page_token": "",
            }

        rows, next_page_token = extract_news_rows_from_response(payload)

        return {
            "ok": True,
            "status_code": response.status_code,
            "message": "Alpaca News 请求成功",
            "rows": rows,
            "next_page_token": next_page_token,
        }

    except Exception as exc:
        return {
            "ok": False,
            "status_code": None,
            "message": "Alpaca News 请求异常",
            "detail": repr(exc),
            "rows": [],
            "next_page_token": "",
        }


def fetch_alpaca_news_for_symbol_chunk(
    symbols: List[str],
    lookback_days: int = DEFAULT_LOOKBACK_DAYS,
    limit: int = DEFAULT_NEWS_LIMIT,
    max_pages: int = 1,
) -> Dict[str, Any]:
    end = utc_now()
    start = end - timedelta(days=max(1, int(lookback_days or DEFAULT_LOOKBACK_DAYS)))

    all_rows: List[Dict[str, Any]] = []
    page_token = ""
    errors: List[Any] = []

    for _ in range(max(1, int(max_pages or 1))):
        result = fetch_alpaca_news_once(
            symbols=symbols,
            start=start,
            end=end,
            limit=limit,
            page_token=page_token,
        )

        if not result.get("ok"):
            errors.append(
                {
                    "message": result.get("message"),
                    "detail": result.get("detail"),
                    "status_code": result.get("status_code"),
                }
            )
            break

        all_rows.extend(result.get("rows", []))

        page_token = result.get("next_page_token", "")

        if not page_token:
            break

    return {
        "ok": len(errors) == 0,
        "symbols": symbols,
        "rows": dedupe_news_items(all_rows),
        "error_count": len(errors),
        "errors": errors,
    }


# ============================================================
# 批量读取入口
# ============================================================

def fetch_alpaca_news(
    symbols: Optional[Iterable[Any]] = None,
    lookback_days: int = DEFAULT_LOOKBACK_DAYS,
    limit_per_request: int = DEFAULT_NEWS_LIMIT,
    max_pages_per_request: int = 1,
    persist: bool = False,
) -> Dict[str, Any]:
    started_at = time.time()
    update_status(
        configured=credentials_ready(),
        run_count=safe_int(_runtime_state.get("run_count")) + 1,
        last_started_at=utc_iso(),
        last_message="正在读取 Alpaca News",
        last_error="",
    )

    clean_symbols = normalize_symbols(symbols)

    if not clean_symbols:
        return {
            "ok": False,
            "module": "alpaca_news_ingestor",
            "module_version": MODULE_VERSION,
            "research_mode": RESEARCH_MODE,
            "generated_at": utc_iso(),
            "message": "未提供股票池，无法读取 Alpaca News",
            "news": [],
            "summary": {
                "symbol_count": 0,
                "news_count": 0,
            },
        }

    chunks = chunk_list(
        clean_symbols,
        MAX_SYMBOLS_PER_REQUEST,
    )

    all_rows: List[Dict[str, Any]] = []
    errors: List[Any] = []

    for chunk in chunks:
        result = fetch_alpaca_news_for_symbol_chunk(
            symbols=chunk,
            lookback_days=lookback_days,
            limit=limit_per_request,
            max_pages=max_pages_per_request,
        )

        all_rows.extend(result.get("rows", []))
        errors.extend(result.get("errors", []))

    news_rows = dedupe_news_items(all_rows)

    generated_at = utc_iso()
    duration_ms = int((time.time() - started_at) * 1000)

    payload = {
        "ok": len(errors) == 0,
        "module": "alpaca_news_ingestor",
        "module_version": MODULE_VERSION,
        "research_mode": RESEARCH_MODE,
        "generated_at": generated_at,
        "message": (
            "Alpaca News 读取成功"
            if len(errors) == 0
            else "Alpaca News 部分读取失败"
        ),
        "summary": {
            "symbol_count": len(clean_symbols),
            "request_chunk_count": len(chunks),
            "news_count": len(news_rows),
            "lookback_days": lookback_days,
            "error_count": len(errors),
            "duration_ms": duration_ms,
        },
        "symbols": clean_symbols,
        "news": news_rows,
        "errors": errors,
        "methodology": {
            "purpose": "直接读取 Alpaca News，为后续事件评分引擎提供新闻输入。",
            "next_step": "event_scoring_engine.py 会把新闻转换为主题事件分，并按事件类型衰减。",
            "note": "本模块不做交易建议，只做资讯读取与标准化。",
        },
    }

    if persist:
        safe_json_write(LATEST_NEWS_FILE, payload)

    if payload["ok"]:
        update_status(
            success_count=safe_int(_runtime_state.get("success_count")) + 1,
            last_success_at=generated_at,
            last_duration_ms=duration_ms,
            last_message=payload["message"],
            latest_news_count=len(news_rows),
            latest_symbol_count=len(clean_symbols),
        )
    else:
        update_status(
            failure_count=safe_int(_runtime_state.get("failure_count")) + 1,
            last_failure_at=generated_at,
            last_duration_ms=duration_ms,
            last_message=payload["message"],
            last_error=json.dumps(errors[:3], ensure_ascii=False),
            latest_news_count=len(news_rows),
            latest_symbol_count=len(clean_symbols),
        )

    return payload


def get_latest_news_snapshot() -> Dict[str, Any]:
    return safe_json_read(
        LATEST_NEWS_FILE,
        default={
            "ok": False,
            "module": "alpaca_news_ingestor",
            "module_version": MODULE_VERSION,
            "research_mode": RESEARCH_MODE,
            "message": "尚未生成 Alpaca News 快照",
            "summary": {
                "symbol_count": 0,
                "news_count": 0,
            },
            "news": [],
            "errors": [],
        },
    )


def get_news_ingestor_status() -> Dict[str, Any]:
    persisted_status = safe_json_read(
        STATUS_FILE,
        default={},
    )

    status = {
        **_runtime_state,
        **persisted_status,
    }

    status["configured"] = credentials_ready()
    status["news_url"] = ALPACA_NEWS_URL
    status["default_lookback_days"] = DEFAULT_LOOKBACK_DAYS
    status["default_news_limit"] = DEFAULT_NEWS_LIMIT
    status["max_symbols_per_request"] = MAX_SYMBOLS_PER_REQUEST

    return {
        "ok": True,
        "status": status,
    }


# ============================================================
# 兼容事件评分模块的输入
# ============================================================

def build_event_inputs_from_news_snapshot(
    snapshot: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    payload = snapshot or get_latest_news_snapshot()
    rows = payload.get("news", [])

    if not isinstance(rows, list):
        return []

    events: List[Dict[str, Any]] = []

    for item in rows:
        if not isinstance(item, dict):
            continue

        title = str(item.get("headline") or "").strip()
        content = str(item.get("content") or item.get("summary") or title).strip()

        if not title and not content:
            continue

        events.append(
            {
                "event_id": item.get("news_id"),
                "title": title,
                "content": content,
                "summary": content,
                "source": item.get("source", "Alpaca News"),
                "url": item.get("url", ""),
                "published_at": item.get("published_at", "--"),
                "symbols": item.get("symbols", []),
                "raw_news": item,
            }
        )

    return events


# ============================================================
# Demo
# ============================================================

def main() -> None:
    demo_symbols = [
        "SPCX",
        "RKLB",
        "ASTS",
        "NVDA",
        "FCX",
    ]

    print("Alpaca News 配置：", "已配置" if credentials_ready() else "未配置")
    print("News URL:", ALPACA_NEWS_URL)
    print()

    result = fetch_alpaca_news(
        symbols=demo_symbols,
        lookback_days=7,
        limit_per_request=20,
        max_pages_per_request=1,
        persist=False,
    )

    print(json.dumps(result.get("summary", {}), ensure_ascii=False, indent=2))
    print()

    for item in result.get("news", [])[:5]:
        print("-", item.get("published_at"), item.get("symbols"), item.get("headline"))


if __name__ == "__main__":
    main()
