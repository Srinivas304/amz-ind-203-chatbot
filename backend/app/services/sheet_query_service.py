import json
import logging
import re
from datetime import date, datetime
from io import BytesIO
from pathlib import Path
from typing import Any, Literal

import gspread
import pandas as pd
from fastapi import UploadFile
from gspread.exceptions import APIError, SpreadsheetNotFound, WorksheetNotFound
from openai import OpenAIError

try:
    from langchain_experimental.agents.agent_toolkits import create_pandas_dataframe_agent
except ImportError:
    from langchain_experimental.agents.agent_toolkits.pandas.base import create_pandas_dataframe_agent

from ..ai.llm import llm
from ..core.config import settings
from ..schemas.sheet_query import SheetQueryResponse


logger = logging.getLogger(__name__)

_BACKEND_DIR = Path(__file__).resolve().parents[2]
_WORKSPACE_DIR = _BACKEND_DIR.parent
_GOOGLE_SHEET_URL_RE = re.compile(r"/spreadsheets/d/([a-zA-Z0-9-_]+)")
_SUPPORTED_EXTENSIONS = {".csv", ".xlsx"}
_QUERY_FILTER_PATTERNS = [
    re.compile(r"\bof\s+([a-zA-Z0-9_ ]+?)\s+(?:is|=|equals?|equal to)\s+['\"]?([^'\",?]+)['\"]?", flags=re.IGNORECASE),
    re.compile(r"\bwhere\s+([a-zA-Z0-9_ ]+?)\s*(?:is|=|equals?|equal to)\s*['\"]?([^'\",?]+)['\"]?", flags=re.IGNORECASE),
    re.compile(r"\b([a-zA-Z0-9_ ]+?)\s*(?:is|=|equals?|equal to)\s*['\"]?([^'\",?]+)['\"]?", flags=re.IGNORECASE),
]


def _resolve_local_path(path_value: str) -> Path:
    path = Path(path_value)
    if path.is_absolute() and path.exists():
        return path

    candidates = [
        (Path.cwd() / path).resolve(),
        (_BACKEND_DIR / path).resolve(),
        (_WORKSPACE_DIR / path).resolve(),
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate

    raise ValueError("Google service account file was not found")


def _build_google_client() -> gspread.Client:
    raw_value = (settings.GOOGLE_SERVICE_ACCOUNT_JSON or "").strip()
    if not raw_value:
        raise ValueError("GOOGLE_SERVICE_ACCOUNT_JSON is not configured")

    if raw_value.startswith("{"):
        try:
            credentials_info = json.loads(raw_value)
        except json.JSONDecodeError as exc:
            raise ValueError("GOOGLE_SERVICE_ACCOUNT_JSON is not valid JSON") from exc
        return gspread.service_account_from_dict(credentials_info)

    credentials_path = _resolve_local_path(raw_value)
    return gspread.service_account(filename=str(credentials_path))


def _extract_sheet_id(sheet_reference: str) -> str:
    value = sheet_reference.strip()
    if not value:
        raise ValueError("Google Sheet URL or ID is required")

    match = _GOOGLE_SHEET_URL_RE.search(value)
    if match:
        return match.group(1)

    if re.fullmatch(r"[a-zA-Z0-9-_]{20,}", value):
        return value

    raise ValueError("Invalid Google Sheet URL or ID")


def _resolve_sheet_reference(sheet_reference: str | None) -> str:
    candidate = (sheet_reference or "").strip()
    if candidate:
        return candidate

    env_sheet_id = (settings.GOOGLE_SHEET_ID or "").strip()
    if env_sheet_id:
        return env_sheet_id

    raise ValueError("Google Sheet ID is required. Set GOOGLE_SHEET_ID in .env or provide a Sheet URL/ID.")


def _normalize_headers(raw_headers: list[Any]) -> list[str]:
    seen: dict[str, int] = {}
    headers: list[str] = []

    for index, header in enumerate(raw_headers, start=1):
        base_name = str(header).strip() or f"column_{index}"
        current_count = seen.get(base_name, 0)
        seen[base_name] = current_count + 1
        headers.append(base_name if current_count == 0 else f"{base_name}_{current_count + 1}")

    return headers


def _normalize_rows(rows: list[list[Any]], width: int) -> list[list[Any]]:
    normalized: list[list[Any]] = []
    for row in rows:
        adjusted = [cell for cell in row[:width]]
        if len(adjusted) < width:
            adjusted.extend([None] * (width - len(adjusted)))
        normalized.append(adjusted)
    return normalized


def _build_dataframe_from_sheet(values: list[list[Any]]) -> pd.DataFrame:
    if not values:
        return pd.DataFrame()

    headers = _normalize_headers(values[0])
    body = _normalize_rows(values[1:], len(headers))
    return pd.DataFrame(body, columns=headers)


def _coerce_json_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (datetime, date, pd.Timestamp)):
        return value.isoformat()
    if isinstance(value, pd.Timedelta):
        return str(value)
    try:
        if pd.isna(value):
            return None
    except TypeError:
        pass
    if hasattr(value, "item"):
        try:
            return value.item()
        except Exception:
            return str(value)
    if isinstance(value, (str, int, float, bool, list, dict)):
        return value
    return str(value)


def _build_preview_rows(dataframe: pd.DataFrame, limit: int = 20) -> list[dict[str, Any]]:
    if dataframe.empty:
        return []

    preview = dataframe.head(limit).copy()
    return [
        {column: _coerce_json_value(value) for column, value in row.items()}
        for row in preview.to_dict(orient="records")
    ]


def _normalize_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.lower())


def _resolve_column_name(raw_name: str, columns: list[str]) -> str | None:
    target = _normalize_key(raw_name)
    if not target:
        return None

    normalized_columns = [(column, _normalize_key(column)) for column in columns]

    for column, normalized in normalized_columns:
        if normalized == target:
            return column

    for column, normalized in normalized_columns:
        if target in normalized or normalized in target:
            return column

    return None


def _extract_query_filters(question: str, columns: list[str]) -> list[tuple[str, str]]:
    extracted: list[tuple[str, str]] = []

    for pattern in _QUERY_FILTER_PATTERNS:
        for match in pattern.finditer(question):
            raw_column = match.group(1).strip()
            raw_value = match.group(2).strip().strip("'\"")
            if not raw_column or not raw_value:
                continue
            resolved_column = _resolve_column_name(raw_column, columns)
            if not resolved_column:
                continue
            extracted.append((resolved_column, raw_value))

    # Deduplicate while preserving order.
    seen: set[tuple[str, str]] = set()
    unique: list[tuple[str, str]] = []
    for item in extracted:
        normalized_item = (item[0], item[1].casefold())
        if normalized_item in seen:
            continue
        seen.add(normalized_item)
        unique.append(item)

    return unique


_ALL_DATA_RE = re.compile(
    r"\b(all|complete|full|entire|every|everything|detail|details|info|information|data|record|records)\b",
    flags=re.IGNORECASE,
)
# Captures: "what is (the) <col>, <col> and <col> (of|where|for|in|from|...)"
_WHAT_IS_RE = re.compile(
    r"\bwhat\s+(?:is|are|was|were)\s+(?:the\s+)?(.+?)(?:\s+(?:of|where|for|when|in|from)\b|[?]|$)",
    flags=re.IGNORECASE,
)
_SHOW_RE = re.compile(
    r"\b(?:show|get|find|display|list|fetch|give|tell)\s+(?:me\s+)?(?:the\s+)?(.+?)(?:\s+(?:of|where|for|when|in|from)\b|[?]|$)",
    flags=re.IGNORECASE,
)


def _extract_requested_columns(question: str, columns: list[str]) -> list[str] | None:
    """Return the subset of columns the user explicitly asked to see, or None for all columns."""
    if _ALL_DATA_RE.search(question):
        return None

    candidates: list[str] = []
    for pattern in (_WHAT_IS_RE, _SHOW_RE):
        match = pattern.search(question)
        if not match:
            continue
        raw = match.group(1).strip()
        parts = re.split(r"\s+and\s+|\s+or\s+|,\s*", raw, flags=re.IGNORECASE)
        for part in parts:
            resolved = _resolve_column_name(part.strip(), columns)
            if resolved:
                candidates.append(resolved)

    # Deduplicate while preserving order
    seen: set[str] = set()
    unique: list[str] = []
    for col in candidates:
        if col not in seen:
            seen.add(col)
            unique.append(col)

    return unique if unique else None


def _build_query_rows(dataframe: pd.DataFrame, question: str, limit: int = 50) -> pd.DataFrame:
    if dataframe.empty:
        return dataframe

    filters = _extract_query_filters(question, [str(column) for column in dataframe.columns])
    if not filters:
        return dataframe.head(20)

    matched = dataframe.copy()
    for column, value in filters:
        series = matched[column].astype(str).str.strip()
        value_normalized = value.casefold()

        exact_mask = series.str.casefold() == value_normalized
        if exact_mask.any():
            matched = matched.loc[exact_mask]
            continue

        # Fallback to contains when exact match is unavailable.
        contains_mask = series.str.casefold().str.contains(re.escape(value_normalized), regex=True)
        matched = matched.loc[contains_mask]

        if matched.empty:
            break

    return matched.head(limit) if not matched.empty else matched


def _format_intermediate_steps(raw_steps: list[Any]) -> list[str]:
    formatted_steps: list[str] = []
    for item in raw_steps:
        if not isinstance(item, tuple) or len(item) != 2:
            formatted_steps.append(str(item))
            continue

        action, observation = item
        action_name = getattr(action, "tool", "agent")
        tool_input = getattr(action, "tool_input", "")
        observation_text = str(observation).strip()
        step_parts = [f"Tool: {action_name}"]
        if tool_input:
            step_parts.append(f"Input: {tool_input}")
        if observation_text:
            step_parts.append(f"Observation: {observation_text}")
        formatted_steps.append(" | ".join(step_parts))

    return formatted_steps


async def _load_uploaded_dataframe(file: UploadFile, worksheet_name: str | None) -> tuple[pd.DataFrame, str, str | None]:
    filename = file.filename or "upload"
    extension = Path(filename).suffix.lower()
    if extension not in _SUPPORTED_EXTENSIONS:
        raise ValueError("Only .csv and .xlsx files are supported")

    content = await file.read()
    if not content:
        raise ValueError("Uploaded file is empty")

    buffer = BytesIO(content)
    if extension == ".csv":
        try:
            dataframe = pd.read_csv(buffer)
        except UnicodeDecodeError:
            buffer.seek(0)
            dataframe = pd.read_csv(buffer, encoding="latin-1")
        return dataframe, filename, None

    workbook = pd.ExcelFile(buffer)
    selected_sheet = worksheet_name or workbook.sheet_names[0]
    dataframe = pd.read_excel(workbook, sheet_name=selected_sheet)
    return dataframe, filename, selected_sheet


async def _load_google_sheet_dataframe(sheet_reference: str, worksheet_name: str | None) -> tuple[pd.DataFrame, str, str | None]:
    client = _build_google_client()
    sheet_id = _extract_sheet_id(_resolve_sheet_reference(sheet_reference))
    try:
        spreadsheet = client.open_by_key(sheet_id)
    except SpreadsheetNotFound as exc:
        raise ValueError("Google Sheet not found. Verify GOOGLE_SHEET_ID and share it with the configured service account.") from exc
    except PermissionError as exc:
        raise ValueError(
            "Google Sheets API is not enabled or the service account does not have access. "
            "Enable it at: https://console.developers.google.com/apis/api/sheets.googleapis.com/overview "
            "and share the sheet with the service account email."
        ) from exc
    except APIError as exc:
        raw = str(exc)
        if "disabled" in raw or "not been used" in raw:
            raise ValueError(
                "Google Sheets API is disabled for this project. "
                "Enable it at: https://console.developers.google.com/apis/api/sheets.googleapis.com/overview"
            ) from exc
        raise ValueError(f"Google Sheets API error: {raw}") from exc

    try:
        worksheet = spreadsheet.worksheet(worksheet_name) if worksheet_name else spreadsheet.get_worksheet(0)
    except WorksheetNotFound as exc:
        raise ValueError(f"Worksheet '{worksheet_name}' was not found in the Google Sheet.") from exc

    if worksheet is None:
        raise ValueError("No worksheet found in the Google Sheet")

    values = worksheet.get_all_values()
    dataframe = _build_dataframe_from_sheet(values)
    return dataframe, spreadsheet.title, worksheet.title


async def query_sheet_data(
    *,
    question: str,
    user_email: str,
    source_type: Literal["upload", "google_sheet"],
    upload_file: UploadFile | None = None,
    google_sheet_reference: str | None = None,
    worksheet_name: str | None = None,
) -> SheetQueryResponse:
    trimmed_question = question.strip()
    if not trimmed_question:
        raise ValueError("Question is required")

    if source_type == "upload":
        if upload_file is None:
            raise ValueError("A CSV or XLSX file is required")
        dataframe, source_name, actual_worksheet = await _load_uploaded_dataframe(upload_file, worksheet_name)
    else:
        dataframe, source_name, actual_worksheet = await _load_google_sheet_dataframe(google_sheet_reference, worksheet_name)

    dataframe.columns = [str(column) for column in dataframe.columns]

    if dataframe.empty and len(dataframe.columns) == 0:
        raise ValueError("The selected sheet does not contain any tabular data")

    prompt = (
        "You are a dataframe analysis assistant. Answer only from the dataframe provided to you. "
        "If the dataframe does not contain enough information, say that clearly. "
        "Keep the answer concise and factual.\n\n"
        f"User question: {trimmed_question}"
    )

    logger.info(
        "sheet_query_started",
        extra={"source_type": source_type, "source_name": source_name, "user_email": user_email},
    )

    try:
        agent = create_pandas_dataframe_agent(
            llm=llm,
            df=dataframe,
            verbose=False,
            return_intermediate_steps=True,
            allow_dangerous_code=True,
        )
        result = await agent.ainvoke(
            {"input": prompt},
            config={"metadata": {"user_email": user_email}},
        )
    except OpenAIError as exc:
        raise RuntimeError(f"LLM request failed: {str(exc)}") from exc
    except Exception as exc:
        logger.exception("sheet_query_failed")
        raise RuntimeError(f"Failed to analyze spreadsheet data: {str(exc)}") from exc

    answer = str(result.get("output") or "").strip()
    if not answer:
        answer = "No answer was produced from the dataframe."

    query_rows = _build_query_rows(dataframe, trimmed_question)

    # Project to only the columns the user explicitly asked about.
    # If no specific columns are mentioned (or "all/details/info" keywords found), show all columns.
    requested_cols = _extract_requested_columns(trimmed_question, list(dataframe.columns))
    if requested_cols:
        valid_cols = [c for c in requested_cols if c in query_rows.columns]
        display_df = query_rows[valid_cols] if valid_cols else query_rows
    else:
        display_df = query_rows

    return SheetQueryResponse(
        success=True,
        sourceType=source_type,
        sourceName=source_name,
        worksheetName=actual_worksheet,
        rowCount=int(len(dataframe.index)),
        columnCount=int(len(dataframe.columns)),
        columns=[str(column) for column in dataframe.columns],
        answer=answer,
        previewRows=_build_preview_rows(display_df),
        intermediateSteps=_format_intermediate_steps(result.get("intermediate_steps") or []),
    )
