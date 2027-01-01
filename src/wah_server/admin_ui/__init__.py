"""Server-rendered admin pages at /admin (dev-docs/01 Clients: Server HTML UI).

Plain HTML forms, no JavaScript. Sign-in is a `wah_session` cookie holding an ordinary session
token; every form carries a CSRF token (see session.py and csrf.py).
"""

from pathlib import Path

from fastapi import APIRouter, FastAPI
from fastapi.staticfiles import StaticFiles

from wah_server.admin_ui import (
    handlers,
    pages_asset_paths,
    pages_asset_types,
    pages_assets,
    pages_audit,
    pages_auth,
    pages_automatic_tags,
    pages_dashboard,
    pages_field_groups,
    pages_field_options,
    pages_file_types,
    pages_files_to_check,
    pages_folder_check,
    pages_keys,
    pages_path_templates,
    pages_project_code,
    pages_project_fields,
    pages_render_presets,
    pages_resolve_projects,
    pages_schema,
    pages_settings,
    pages_software,
    pages_storage_roots,
    pages_tables,
    pages_tokens,
    pages_users,
    pages_workflows,
    pages_workstations,
)
from wah_server.admin_ui.session import (
    LoginRequiredError,
    PageForbiddenError,
    PasswordChangeRequiredError,
)
from wah_server.errors import AppError

STATIC_DIR = Path(__file__).parent / "static"

router = APIRouter(include_in_schema=False)
for module in (
    pages_auth,
    pages_dashboard,
    pages_asset_paths,
    pages_assets,
    pages_settings,
    pages_files_to_check,
    pages_schema,
    pages_users,
    pages_keys,
    pages_workstations,
    pages_storage_roots,
    pages_automatic_tags,  # before the tags, whose pages take any name
    pages_asset_types,
    pages_file_types,
    pages_project_fields,
    pages_field_groups,
    pages_field_options,
    pages_path_templates,
    pages_workflows,
    pages_project_code,
    pages_tokens,
    pages_folder_check,
    pages_render_presets,
    pages_resolve_projects,
    pages_software,
    pages_audit,
    pages_tables,
):
    router.include_router(module.router, prefix="/admin")


def install_admin_ui(app: FastAPI) -> None:
    """Mount the pages and stylesheet; errors under /admin render as pages, not JSON."""
    app.mount("/admin/static", StaticFiles(directory=STATIC_DIR), name="admin-static")
    app.include_router(router)
    app.add_exception_handler(LoginRequiredError, handlers.login_required)
    app.add_exception_handler(PasswordChangeRequiredError, handlers.password_change_required)
    app.add_exception_handler(PageForbiddenError, handlers.page_forbidden)
    # Replaces the JSON handler from install_error_handlers; it still answers outside /admin.
    app.add_exception_handler(AppError, handlers.app_error_page)
    app.middleware("http")(handlers.security_headers_middleware)
