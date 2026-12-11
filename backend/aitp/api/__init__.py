"""API 蓝图注册。所有业务路由统一挂在 /api/v1 下，每个资源一个前缀，避免路由冲突。"""

from __future__ import annotations

from flask import Flask


def register_blueprints(app: Flask) -> None:
    from .ai import bp as ai_bp
    from .ai_records import bp as ai_records_bp
    from .attachments import bp as attachments_bp
    from .auth import bp as auth_bp
    from .automation import bp as automation_bp
    from .badges import bp as badges_bp
    from .bugs import bp as bugs_bp
    from .cases import bp as cases_bp
    from .ci import bp as ci_bp
    from .data_pools import bp as data_pools_bp
    from .doc_templates import bp as doc_templates_bp
    from .evals import bp as evals_bp
    from .execution_matrices import bp as execution_matrices_bp
    from .auth_sessions import bp as auth_sessions_bp
    from .exploratory import bp as exploratory_bp
    from .external_imports import bp as external_imports_bp
    from .fix_suggestions import bp as fix_suggestions_bp
    from .api_scenarios import bp as api_scenarios_bp
    from .schedules import bp as schedules_bp
    from .knowledge import bp as knowledge_bp
    from .local_pool import bp as local_pool_bp
    from .lab import bp as lab_bp
    from .mcp import bp as mcp_bp
    from .meta import bp as meta_bp
    from .modules import bp as modules_bp
    from .onboarding import bp as onboarding_bp
    from .insights import bp as insights_bp
    from .projects import bp as projects_bp
    from .project_packages import bp as project_packages_bp
    from .project_stakeholders import bp as project_stakeholders_bp
    from .project_versions import bp as project_versions_bp
    from .relations import bp as relations_bp
    from .regressions import bp as regressions_bp
    from .retention import bp as retention_bp
    from .release_gates import bp as release_gates_bp
    from .reports import bp as reports_bp
    from .requirements import bp as requirements_bp
    from .search import bp as search_bp
    from .sql_analyses import bp as sql_analyses_bp
    from .sql_scripts import bp as sql_scripts_bp
    from .settings import bp as settings_bp
    from .tasks import bp as tasks_bp
    from .test_data import bp as test_data_bp
    from .test_envs import bp as test_envs_bp
    from .test_plans import bp as test_plans_bp
    from .test_runs import bp as test_runs_bp
    from .todos import bp as todos_bp
    from .ui_heal import bp as ui_heal_bp
    from .update import bp as update_bp
    from .traceability import bp as traceability_bp
    from .validation import bp as validation_bp
    from .workbench import bp as workbench_bp

    for bp, prefix in (
        (auth_bp, "/api/v1/auth"),
        (attachments_bp, "/api/v1/attachments"),
        (workbench_bp, "/api/v1/workbench"),
        (badges_bp, "/api/v1/badges"),
        (lab_bp, "/api/v1/lab"),
        (ai_bp, "/api/v1/ai"),
        (ai_records_bp, "/api/v1/ai-records"),
        (search_bp, "/api/v1/search"),
        (sql_analyses_bp, "/api/v1/sql-analyses"),
        (projects_bp, "/api/v1/projects"),
        (project_packages_bp, "/api/v1/project-packages"),
        (project_versions_bp, "/api/v1/project-versions"),
        (project_stakeholders_bp, "/api/v1/project-stakeholders"),
        (requirements_bp, "/api/v1/requirements"),
        (modules_bp, "/api/v1/modules"),
        (cases_bp, "/api/v1/test-cases"),
        (data_pools_bp, "/api/v1/data-pools"),
        (doc_templates_bp, "/api/v1/doc-templates"),
        (execution_matrices_bp, "/api/v1/execution-matrices"),
        (exploratory_bp, "/api/v1/exploratory"),
        (api_scenarios_bp, "/api/v1/api-scenarios"),
        (schedules_bp, "/api/v1/schedules"),
        (external_imports_bp, "/api/v1/external-imports"),
        (bugs_bp, "/api/v1/bugs"),
        (fix_suggestions_bp, "/api/v1/fix-suggestions"),
        (auth_sessions_bp, "/api/v1/auth-sessions"),
        (knowledge_bp, "/api/v1/knowledge"),
        (local_pool_bp, "/api/v1/knowledge/pools"),
        (reports_bp, "/api/v1/reports"),
        (regressions_bp, "/api/v1/regressions"),
        (retention_bp, "/api/v1/retention"),
        (test_plans_bp, "/api/v1/test-plans"),
        (test_runs_bp, "/api/v1/test-runs"),
        (ci_bp, "/api/v1/ci"),
        (traceability_bp, "/api/v1/traceability"),
        (release_gates_bp, "/api/v1/release-gates"),
        (evals_bp, "/api/v1/evals"),
        (relations_bp, "/api/v1/relations"),
        (todos_bp, "/api/v1/todos"),
        (ui_heal_bp, "/api/v1/ui-heal"),
        (update_bp, "/api/v1/system"),
        (test_data_bp, "/api/v1/test-data"),
        (test_envs_bp, "/api/v1/test-envs"),
        (tasks_bp, "/api/v1/tasks"),
        (automation_bp, "/api/v1/automation"),
        (sql_scripts_bp, "/api/v1"),
        (validation_bp, "/api/v1/validation"),
        (settings_bp, "/api/v1/settings"),
        (meta_bp, "/api/v1/meta"),
        (onboarding_bp, "/api/v1/onboarding"),
        (insights_bp, "/api/v1/insights"),
        (mcp_bp, "/api/v1/mcp"),
    ):
        app.register_blueprint(bp, url_prefix=prefix)
