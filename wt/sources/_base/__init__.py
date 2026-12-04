"""wt.sources._base — shared mechanisms factored out of the source packages
(court, edgar, fara, fec, gleif, usa).

Four modules, all pure parameterized mechanism — no source-specific policy:

  client.py    BaseClient: the rate-limit + retry HTTP transport loop that was
               copied near-verbatim across the 7 *_client.py files.
  names.py     The token-parse core (ROMAN, is_numeral/_num, parse) and the
               shared reject-rule helpers duplicated across 6/7 resolvers.
               Constant sets (FORM_TOKENS, GENERIC, role lists) stay with the
               callers — they differ between sources by design.
  searchlog.py The per-job search log (work/<job>/search_log.csv) and the search
               record rendered from it by code;
               BaseClient writes a row per request when handed a SearchLog.
  applyutil.py The semicolon-union identifier fill (_add_cik/_add_fara/
               _add_ein/_add_uei), next_s_id document-id minting, and the
               notes-append idiom.

Source-specific adjudication gates, constant sets, and canonical-write policy
stay OUT of this package. Port agents that cannot express a source's exact
behavior with this API must keep that code local — _base never bends a
source's semantics.
"""
from wt.sources._base.client import (
    BaseClient,
    linear_backoff,
    per_status_backoff,
    retry_after_backoff,
    retry_on,
)
from wt.sources._base.names import (
    ROMAN,
    _num,
    core_mismatch,
    extra_role,
    forms_mismatch,
    is_numeral,
    numerals_mismatch,
    parse,
    reject_rules,
    tokenize,
)
from wt.sources._base.searchlog import (
    READ_LEVELS,
    SEARCH_LOG_COLUMNS,
    VERDICTS,
    SearchLog,
    absences_table,
    search_log_path,
    write_search_record,
)
from wt.sources._base.applyutil import (
    append_note,
    wrap_external,
    next_s_id,
    union_plain,
    union_semicolon,
)

__all__ = [
    "BaseClient", "linear_backoff", "per_status_backoff",
    "retry_after_backoff", "retry_on",
    "ROMAN", "_num", "is_numeral", "tokenize", "parse",
    "forms_mismatch", "numerals_mismatch", "core_mismatch", "extra_role",
    "reject_rules",
    "union_semicolon", "union_plain", "next_s_id", "append_note", "wrap_external",
    "SearchLog", "SEARCH_LOG_COLUMNS", "VERDICTS", "READ_LEVELS",
    "search_log_path", "write_search_record", "absences_table",
]
