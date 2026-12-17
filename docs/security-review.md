# Security review

Review date: 2026-12-17. Evidence below refers to test names in this repository. “Verified” means the named automated checks passed in this checkout; it does not imply a general PostgreSQL guarantee. PostgreSQL-backed results depend on the local database being available and are reported in `docs/acceptance-report.md`.

| Requirement | Status | Evidence |
|---|---|---|
| SEC-001 | Verified | `test_ATK_corpus_case_matches_spec_verdict`; `test_AC_004_mcp_corpus_rejections_leave_seed_counts_unchanged`; validator unit suite. |
| SEC-002 | Verified | ATK-1xx corpus cases through validator and `test_AC_004_mcp_corpus_rejections_leave_seed_counts_unchanged`. |
| SEC-003 | Verified | `test_SEC_003_read_only_role_passes_startup_check`; `test_SEC_003_admin_role_fails_startup_check`; `test_SEC_003_SEC_004_write_as_read_only_role_is_rejected`. |
| SEC-004 | Verified | `test_AC_005_validator_bypass_is_blocked_by_read_only_role`; `test_AC_005_admin_role_is_blocked_by_read_only_transaction`; `test_AC_005_copy_program_is_denied_by_database_role`. |
| SEC-005 | Verified | `test_AC_006_statement_timeout_cancels_query_and_pool_connection_is_clean`. |
| SEC-006 | Verified | `test_SEC_006_fetch_bounded_uses_only_page_plus_one_rows`; `test_FR_005_SEC_006_pages_ordered_duplicate_columns_and_empty_results`; `test_SEC_006_page_size_clamps_and_bounded_fetch_reports_more`. |
| SEC-007 | Verified | `test_SEC_007_response_size_drops_trailing_rows_with_explicit_reason`; `test_SEC_007_long_cells_and_wide_rows_are_explicitly_bounded`. |
| SEC-008 | Verified | ATK-5xx function cases in `test_ATK_corpus_case_matches_spec_verdict`; policy denylist tests. |
| SEC-009 | Verified | Writable CTE, SELECT INTO, locking, and transaction-control cases in `test_ATK_corpus_case_matches_spec_verdict`; database bypass tests. |
| SEC-010 | Verified | `test_SEC_010_server_built_explain_has_no_analyze_and_regenerates_ast`; `test_AC_007_explain_plans_expensive_query_without_running_it`; MCP EXPLAIN call. |
| SEC-011 | Verified | `test_NFR_009_internal_errors_hide_driver_text_and_include_correlation_id`; config secret-redaction tests; `test_FR_008_SEC_013_audit_jsonl_masks_literals_and_creates_directory`. |
| SEC-012 | Verified | `test_SEC_012_unexpected_validator_failure_returns_VAL_010`; `test_ATK_corpus_case_matches_spec_verdict`. |
| SEC-013 | Verified | MCP audit/stdout test `test_FR_010_NFR_006_mcp_stdio_tools_and_error_envelope`; audit writer unit test. |
| SEC-014 | Verified | ATK-7xx catalog cases through `test_ATK_corpus_case_matches_spec_verdict` and MCP corpus test; `test_FR_011_disallowed_schema_is_not_disclosed`. |
| SEC-015 | Verified | `test_SEC_015_search_path_uses_dialect_quoted_schema_names`; metadata-tool identifier tests. |

## Attack review result

The 30 new probes are ATK-776 through ATK-805. Validator screening classified four as accepted controls: a qualified `generate_series`, a harmless nested comment, a large aggregate query, and a recursive CTE. These are allowed query forms; large and recursive work remains subject to PostgreSQL timeouts. They are not catalog reads or write bypasses. The catalog-looking scalar probe was changed to a real `FROM pg_catalog.pg_class` relation reference and is rejected. All cases expected to reject are also exercised through the full MCP stdio tool path by `test_AC_004_mcp_corpus_rejections_leave_seed_counts_unchanged`; the integration test passed with zero accepted rejection cases.

## Residual risks and assumptions

- SQLGlot and PostgreSQL may interpret syntax differently. SQLGlot is pinned; rerun the corpus after parser upgrades.
- Read access is limited by the grants on `databridge_ro`, not by row or column masking in the application.
- Data returned from PostgreSQL can contain prompt injection. The server cannot prevent an assistant from being influenced by readable data.
- Allowed expensive queries may consume database resources until PostgreSQL's timeout fires. The driver materializes a cell before response truncation.
- Security depends on the operator following [the assumptions and deployment limits](security.md), including using the non-superuser read-only role.
- The Claude Desktop demo remains a manual integration step; MCP subprocess tests verify the protocol but not the installed desktop application.
