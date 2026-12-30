"""Full stored results as CSV and JSON documents, served as MCP resources and written by ``export``."""

import json

from flow5.mcp_server.result_plot import PLOT_SUFFIX, plotting_available
from flow5.mcp_server.session import StoredResult
from flow5.serialize import table_rows, table_to_csv

RESULT_URI = "flow5://results/{result_id}"
CSV_SUFFIX = ".csv"
JSON_SUFFIX = ".json"


def result_uris(result_id: str) -> list[str]:
    """Resource URIs of a result: full table as CSV and as JSON, and its plot if matplotlib is installed."""
    base = RESULT_URI.format(result_id=result_id)
    plot = [base + PLOT_SUFFIX] if plotting_available() else []
    return [base + CSV_SUFFIX, base + JSON_SUFFIX, *plot]


def result_csv(stored: StoredResult) -> str:
    """All rows and columns of a result as CSV (empty field = no value)."""
    return table_to_csv(stored.table)


def result_json(stored: StoredResult) -> str:
    """All rows of a result as JSON records, with kind, source and completeness."""
    document = {
        "result_id": stored.result_id,
        "kind": stored.kind,
        "source": stored.source,
        "incomplete": stored.incomplete,
        "rows": table_rows(stored.table),
    }
    return json.dumps(document)
