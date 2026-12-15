"""Declarative AST, function, and relation policy (SEC-008, SEC-009, SEC-014)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from databridge.config import Settings

# SQLGlot 30.40.0 expression class names observed from PostgreSQL-dialect probes.
ALLOWED_NODE_TYPES = frozenset(
    {
        "Add",
        "Alias",
        "And",
        "Anonymous",
        "Array",
        "Abs",
        "Avg",
        "Between",
        "Boolean",
        "Case",
        "Cast",
        "Ceil",
        "Column",
        "Coalesce",
        "Concat",
        "CTE",
        "Count",
        "CurrentDate",
        "CurrentTimestamp",
        "DataType",
        "DataTypeParam",
        "Distinct",
        "Div",
        "Dot",
        "EQ",
        "Except",
        "Exists",
        "Explode",
        "ExplodingGenerateSeries",
        "Extract",
        "Floor",
        "From",
        "GT",
        "GTE",
        "Greatest",
        "Group",
        "Having",
        "Identifier",
        "If",
        "ILike",
        "In",
        "IntDiv",
        "Intersect",
        "Interval",
        "Is",
        "JSONExtract",
        "JSONExtractScalar",
        "JSONPath",
        "JSONPathKey",
        "JSONPathRoot",
        "Join",
        "Lateral",
        "Lag",
        "Lead",
        "Least",
        "Length",
        "Limit",
        "Literal",
        "Lower",
        "LT",
        "LTE",
        "Mod",
        "Max",
        "Min",
        "Mul",
        "NEQ",
        "Neg",
        "Not",
        "Null",
        "Nullif",
        "Offset",
        "Or",
        "Order",
        "Ordered",
        "Paren",
        "Pow",
        "Rank",
        "Replace",
        "Round",
        "RowNumber",
        "Select",
        "Star",
        "Sqrt",
        "Substring",
        "Sum",
        "Sub",
        "Subquery",
        "Table",
        "TableAlias",
        "TimeToStr",
        "TimestampTrunc",
        "Tuple",
        "Union",
        "Unnest",
        "Upper",
        "Values",
        "Var",
        "Where",
        "Window",
        "WindowSpec",
        "With",
    }
)

# Function names are SQLGlot's canonical Func.sql_name() values for typed
# functions, or normalized source names for Anonymous calls.
ALLOWED_FUNCTIONS = frozenset(
    {
        "abs",
        "age",
        "and",
        "array",
        "array_agg",
        "avg",
        "bool_and",
        "bool_or",
        "case",
        "ceil",
        "coalesce",
        "concat",
        "concat_ws",
        "count",
        "current_date",
        "current_time",
        "current_timestamp",
        "date_part",
        "date_trunc",
        "dense_rank",
        "exists",
        "exp",
        "explode",
        "exploding_generate_series",
        "extract",
        "first_value",
        "floor",
        "greatest",
        "generate_series",
        "group_concat",
        "if",
        "json_array_elements",
        "json_build_array",
        "json_build_object",
        "json_each",
        "json_extract",
        "json_extract_scalar",
        "json_object_keys",
        "jsonb_array_elements",
        "jsonb_build_array",
        "jsonb_build_object",
        "jsonb_each",
        "jsonb_object_keys",
        "lag",
        "last_value",
        "lead",
        "least",
        "length",
        "lower",
        "max",
        "min",
        "mod",
        "now",
        "nullif",
        "not",
        "ntile",
        "or",
        "power",
        "rank",
        "row_number",
        "round",
        "replace",
        "sqrt",
        "string_agg",
        "substring",
        "sum",
        "timestamp_trunc",
        "time_to_str",
        "to_char",
        "trim",
        "upper",
        "unnest",
        "cast",
    }
)

# This denylist is deliberately a constant frozenset, not Settings input.
HARD_DENIED_FUNCTIONS = frozenset(
    {
        "lo_export",
        "lo_import",
        "nextval",
        "pg_cancel_backend",
        "pg_current_logfile",
        "pg_read_binary_file",
        "pg_read_file",
        "pg_reload_conf",
        "pg_rotate_logfile",
        "pg_stat_file",
        "pg_terminate_backend",
        "query_to_xml",
        "query_to_xml_and_xmlschema",
        "set_config",
        "setval",
        "table_to_xml",
        "table_to_xml_and_xmlschema",
    }
)

HARD_DENIED_FUNCTION_PREFIXES = frozenset(
    {
        "cursor_to_xml",
        "database_to_xml",
        "dblink",
        "lo_",
        "pg_advisory_",
        "pg_ls_",
        "pg_sleep",
        "pg_stat_get_",
        "pg_try_advisory_",
        "query_to_xml",
        "schema_to_xml",
        "table_to_xml",
    }
)

BLOCKED_RELATIONS = frozenset(
    {
        "pg_authid",
        "pg_file_settings",
        "pg_hba_file_rules",
        "pg_largeobject",
        "pg_shadow",
        "pg_stat_activity",
        "pg_user_mapping",
    }
)

ALLOWED_CATALOG_RELATIONS: frozenset[str] = frozenset()

DML_DDL_NODE_TYPES = frozenset(
    {
        "Alter",
        "Analyze",
        "Call",
        "Cluster",
        "Close",
        "Comment",
        "Copy",
        "Create",
        "Deallocate",
        "Declare",
        "Delete",
        "Do",
        "Drop",
        "Execute",
        "Fetch",
        "Grant",
        "Insert",
        "Listen",
        "Merge",
        "Notify",
        "Prepare",
        "Refresh",
        "Reindex",
        "Revoke",
        "Set",
        "TruncateTable",
        "Update",
        "Vacuum",
    }
)

QUERY_ROOT_TYPES = frozenset({"Select", "Union", "Intersect", "Except"})


@dataclass(frozen=True, slots=True)
class SecurityPolicy:
    """Runtime schema/length settings plus immutable v1 AST policies (FR-011, VAL-011)."""

    allowed_schemas: frozenset[str]
    max_query_length: int

    node_type_allowlist: ClassVar[frozenset[str]] = ALLOWED_NODE_TYPES
    allowed_functions: ClassVar[frozenset[str]] = ALLOWED_FUNCTIONS
    hard_denied_functions: ClassVar[frozenset[str]] = HARD_DENIED_FUNCTIONS
    hard_denied_function_prefixes: ClassVar[frozenset[str]] = HARD_DENIED_FUNCTION_PREFIXES
    blocked_relations: ClassVar[frozenset[str]] = BLOCKED_RELATIONS
    allowed_catalog_relations: ClassVar[frozenset[str]] = ALLOWED_CATALOG_RELATIONS
    dml_ddl_node_types: ClassVar[frozenset[str]] = DML_DDL_NODE_TYPES
    query_root_types: ClassVar[frozenset[str]] = QUERY_ROOT_TYPES

    @classmethod
    def from_settings(cls, settings: Settings) -> SecurityPolicy:
        """Build the policy inputs from validated Settings (FR-009, FR-011, VAL-011)."""
        return cls(
            allowed_schemas=frozenset(schema.casefold() for schema in settings.allowed_schemas),
            max_query_length=settings.max_query_length,
        )
