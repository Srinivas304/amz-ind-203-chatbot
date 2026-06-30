import logging
import re
from typing import Any

from openai import OpenAIError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ..ai.llm import openai_client
from ..core.config import settings
from ..schemas.db_search import DbSearchResponse


logger = logging.getLogger(__name__)

# Case-insensitive keyword block list for read-only protection.
_BLOCKED_KEYWORDS = ("INSERT", "UPDATE", "DELETE", "DROP", "TRUNCATE", "ALTER")


def _extract_sql(model_output: str) -> str:
    cleaned = model_output.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:sql)?", "", cleaned, flags=re.IGNORECASE).strip()
        cleaned = re.sub(r"```$", "", cleaned).strip()

    # Keep only first statement and prevent stacked queries.
    if cleaned.endswith(";"):
        cleaned = cleaned[:-1].strip()
    if ";" in cleaned:
        raise ValueError("Multiple SQL statements are not allowed")

    return cleaned


def _validate_read_only_sql(sql: str) -> str:
    normalized = sql.strip()
    if not normalized:
        raise ValueError("Generated SQL is empty")

    lowered = normalized.lower()
    if not (lowered.startswith("select") or lowered.startswith("with")):
        raise ValueError("Only SELECT queries are allowed")

    if "--" in normalized or "/*" in normalized or "*/" in normalized:
        raise ValueError("SQL comments are not allowed")

    upper_sql = normalized.upper()
    for keyword in _BLOCKED_KEYWORDS:
        if re.search(rf"\b{keyword}\b", upper_sql, flags=re.IGNORECASE):
            raise ValueError(f"Blocked SQL keyword detected: {keyword}")

    return normalized


def _ensure_reasonable_limit(sql: str, max_rows: int = 200) -> str:
    # Always wrap the SQL to enforce a maximum row window for safety and consistent output.
    # This ensures the generated SQL is always:
    # SELECT * FROM (<original_sql>) AS db_search_result LIMIT 200
    return f"SELECT * FROM ({sql}) AS db_search_result LIMIT {max_rows}"


async def _fetch_schema_context(db: AsyncSession) -> str:
    schema_sql = text(
        """
        SELECT table_name, column_name, data_type
        FROM information_schema.columns
        WHERE table_schema = 'public'
        ORDER BY table_name, ordinal_position
        """
    )

    try:
        result = await db.execute(schema_sql)
        rows = result.mappings().all()
    except Exception:
        return "Schema introspection unavailable."

    if not rows:
        return "No public tables found."

    grouped: dict[str, list[str]] = {}
    for row in rows:
        table_name = str(row.get("table_name") or "")
        column_name = str(row.get("column_name") or "")
        data_type = str(row.get("data_type") or "")
        if not table_name or not column_name:
            continue
        grouped.setdefault(table_name, []).append(f"{column_name} ({data_type})")

    lines: list[str] = []
    for table_name, columns in grouped.items():
        cols = ", ".join(columns)
        lines.append(f"{table_name}: {cols}")

    return "\n".join(lines)


async def _generate_sql(nl_query: str, schema_context: str, user_email: str) -> str:
    prompt = (
        "You are an expert PostgreSQL assistant. Convert the natural language request into a single, "
        "safe, read-only SQL statement for PostgreSQL.\n\n"
        "Rules:\n"
        "1) Output SQL only, no markdown, no explanation.\n"
        "2) Only SELECT/CTE read queries.\n"
        "3) Never use INSERT, UPDATE, DELETE, DROP, TRUNCATE, ALTER.\n"
        "4) Prefer public schema tables from the provided schema context.\n"
        "5) If user asks for top/best, use ORDER BY + LIMIT.\n\n"
        f"Schema context:\n{schema_context}\n\n"
        f"Natural language query:\n{nl_query}"
    )

    try:
        response = openai_client.chat.completions.create(
            model=settings.LLM_MODEL,
            messages=[
                {"role": "system", "content": "Generate safe PostgreSQL SELECT SQL only."},
                {"role": "user", "content": prompt},
            ],
            temperature=0,
            user=user_email,
            extra_body={
                "metadata": {
                    "application": settings.APP_NAME,
                    "environment": settings.ENVIRONMENT,
                }
            },
        )
    except OpenAIError as exc:
        raise RuntimeError(f"LLM SQL generation failed: {str(exc)}")

    content = response.choices[0].message.content if response.choices else ""
    if not content:
        raise ValueError("LLM returned empty SQL output")

    return str(content)


def _build_response(sql: str, rows: list[dict[str, Any]]) -> DbSearchResponse:
    if len(rows) == 1 and len(rows[0]) == 1:
        key = next(iter(rows[0]))
        value = rows[0][key]
        if isinstance(value, (int, float)):
            return DbSearchResponse(
                success=True,
                queryType="count",
                generatedSql=sql,
                data={"count": value},
            )

    return DbSearchResponse(
        success=True,
        queryType="table",
        generatedSql=sql,
        data=rows,
    )


async def execute_nl_db_query(
    nl_query: str,
    user_email: str,
    db: AsyncSession,
) -> DbSearchResponse:
    schema_context = await _fetch_schema_context(db)
    raw_sql = await _generate_sql(nl_query=nl_query, schema_context=schema_context, user_email=user_email)
    extracted_sql = _extract_sql(raw_sql)
    validated_sql = _validate_read_only_sql(extracted_sql)
    executable_sql = _ensure_reasonable_limit(validated_sql)

    logger.info("db_search_generated_sql", extra={"sql": executable_sql, "user_email": user_email})

    try:
        # Add a DB timeout guard for long-running queries.
        bind = db.get_bind()
        dialect_name = bind.dialect.name if bind is not None else ""

        if dialect_name == "postgresql":
            await db.execute(text("SET LOCAL statement_timeout = 8000"))
            result = await db.execute(text(executable_sql))
            rows = [dict(row) for row in result.mappings().all()]
        else:
            result = await db.execute(text(executable_sql))
            rows = [dict(row) for row in result.mappings().all()]
    except Exception as exc:
        logger.exception("db_search_execution_failed")
        raise RuntimeError(f"SQL execution failed: {str(exc)}")

    return _build_response(executable_sql, rows)
