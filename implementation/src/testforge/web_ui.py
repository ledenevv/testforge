"""Local-only FastAPI dashboard shell."""

import hashlib
import hmac
import secrets
import sqlite3
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from testforge.web_ui_catalog import CatalogError, WebCatalog
from testforge.web_ui_reports import build_run_details, run_duration_ms, safe_reason
from testforge.web_ui_runner import WebRunWorker
from testforge.web_ui_store import Project, ProjectStore
from testforge.web_ui_readiness import (
    PROFILE_MODES, ProfileReadiness, profile_fingerprint, profile_reason, project_readiness,
)

UI_HOST = "127.0.0.1"
UI_PORT = 8766
UI_HOST_HEADER = f"{UI_HOST}:{UI_PORT}"
UI_ORIGIN = f"http://{UI_HOST_HEADER}"
TEMPLATE_DIRECTORY = Path(__file__).parent / "templates"

templates = Jinja2Templates(directory=str(TEMPLATE_DIRECTORY))


async def require_csrf(request: Request) -> None:
    if request.method != "POST":
        return

    form = await request.form()
    submitted_token = form.get("csrf_token")
    expected_token = request.app.state.csrf_token
    if (
        not isinstance(submitted_token, str)
        or not submitted_token.isascii()
        or not hmac.compare_digest(submitted_token.encode("ascii"), expected_token.encode("ascii"))
    ):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")


def create_app(data_dir: Path, *, workspace_root: Path | None = None) -> FastAPI:
    """Create the UI app without creating or changing its data directory."""
    projects = ProjectStore(data_dir)
    workspace = (Path.cwd() if workspace_root is None else workspace_root).resolve()
    catalog = WebCatalog(workspace)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        projects.recover_runs()
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="testforge-web") as executor:
            app.state.run_worker = WebRunWorker(projects, workspace / "runs/web", executor)
            try:
                yield
            finally:
                app.state.run_worker = None

    application = FastAPI(
        lifespan=lifespan,
        dependencies=[Depends(require_csrf)],
        openapi_url=None,
        docs_url=None,
        redoc_url=None,
    )
    application.state.data_dir = Path(data_dir)
    application.state.runs_root = workspace / "runs/web"
    application.state.csrf_token = secrets.token_urlsafe(32)
    application.state.run_worker = None

    def project_context(project, **values):
        return {
            "project": project,
            "suites": catalog.suites(),
            "profiles": catalog.profiles(),
            "attachments": projects.attachments(project.id),
            "runs": [
                {
                    "record": run,
                    "duration_ms": run_duration_ms(run),
                    "reason": safe_reason(run.reason),
                }
                for run in projects.list_runs(project.id)
            ],
            **values,
        }

    def attached_project(project_id: int, suite_id: str, profile_id: str) -> Project:
        project = projects.get(project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        if not any(
            item.suite_id == suite_id and item.profile_id == profile_id
            for item in projects.attachments(project_id)
        ):
            raise HTTPException(status_code=404, detail="Attached suite not found")
        return project

    def readiness(request: Request) -> ProfileReadiness:
        worker = request.app.state.run_worker
        if worker is None:
            return ProfileReadiness()
        return project_readiness(projects.latest_profile_run(), profile_fingerprint(worker.profile_key))

    @application.middleware("http")
    async def enforce_local_http_policy(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        if request.headers.getlist("host") != [UI_HOST_HEADER]:
            return PlainTextResponse("Invalid Host header", status_code=400)

        if request.method not in {"GET", "HEAD", "POST"}:
            return PlainTextResponse("Method not allowed", status_code=405)

        if request.method == "POST" and request.headers.getlist("origin") != [UI_ORIGIN]:
            return PlainTextResponse("Invalid Origin header", status_code=403)

        return await call_next(request)

    @application.api_route("/", methods=["GET", "HEAD"], name="dashboard")
    def dashboard(request: Request) -> HTMLResponse:
        return templates.TemplateResponse(
            request=request,
            name="dashboard.html",
            context={"title": "TestForge", "projects": projects.list()},
        )

    @application.get("/projects/new", response_class=HTMLResponse, name="new_project")
    async def new_project(request: Request) -> HTMLResponse:
        return templates.TemplateResponse(request=request, name="product_form.html")

    @application.post("/projects", name="create_project")
    def create_project(
        request: Request,
        name: Annotated[str, Form()] = "",
        url: Annotated[str, Form()] = "",
    ) -> Response:
        try:
            project = projects.create(name, url)
        except ValueError as error:
            return templates.TemplateResponse(
                request=request,
                name="product_form.html",
                context={"error": str(error)},
                status_code=422,
            )
        return RedirectResponse(
            request.url_for("project_detail", project_id=project.id), status_code=303
        )

    @application.get("/projects/{project_id}", response_class=HTMLResponse, name="project_detail")
    def project_detail(request: Request, project_id: int) -> HTMLResponse:
        project = projects.get(project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        return templates.TemplateResponse(
            request=request, name="product_detail.html", context=project_context(project)
        )

    @application.post("/projects/{project_id}/attachments", name="attach_suite")
    def attach_suite(
        request: Request,
        project_id: int,
        suite_id: Annotated[str, Form()] = "",
        profile_id: Annotated[str, Form()] = "",
    ) -> Response:
        project = projects.get(project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        try:
            catalog.resolve(project.origin, suite_id, profile_id)
        except CatalogError as error:
            return templates.TemplateResponse(
                request=request,
                name="product_detail.html",
                context=project_context(project, error=str(error)),
                status_code=422,
            )
        projects.attach(project_id, suite_id, profile_id)
        return RedirectResponse(
            request.url_for(
                "suite_detail", project_id=project_id, suite_id=suite_id, profile_id=profile_id
            ),
            status_code=303,
        )

    @application.get(
        "/projects/{project_id}/suites/{suite_id}/{profile_id}",
        response_class=HTMLResponse,
        name="suite_detail",
    )
    def suite_detail(
        request: Request,
        project_id: int,
        suite_id: str,
        profile_id: str,
        test_id: str | None = None,
    ) -> HTMLResponse:
        project = attached_project(project_id, suite_id, profile_id)
        try:
            selection = catalog.resolve(project.origin, suite_id, profile_id, test_id or None)
        except CatalogError as error:
            return templates.TemplateResponse(
                request=request,
                name="suite_detail.html",
                context={"project": project, "error": str(error)},
                status_code=422,
            )
        return templates.TemplateResponse(
            request=request,
            name="suite_detail.html",
            context={"project": project, "selection": selection, "readiness": readiness(request)},
        )

    @application.post(
        "/projects/{project_id}/suites/{suite_id}/{profile_id}/profile/{operation}",
        name="profile_operation",
    )
    def profile_operation(
        request: Request, project_id: int, suite_id: str, profile_id: str, operation: str,
    ) -> RedirectResponse:
        project = attached_project(project_id, suite_id, profile_id)
        try:
            selection = catalog.resolve(project.origin, suite_id, profile_id)
        except CatalogError as error:
            raise HTTPException(status_code=422, detail=str(error)) from None
        if selection.kind != "beta" or operation not in {"login", "preflight"}:
            raise HTTPException(status_code=422, detail="Choose a beta profile operation.")
        return submit_selection(request, project, selection, profile_operation=f"profile-{operation}")

    @application.post(
        "/projects/{project_id}/suites/{suite_id}/{profile_id}/runs", name="start_run"
    )
    def start_run(
        request: Request,
        project_id: int,
        suite_id: str,
        profile_id: str,
        test_id: Annotated[str, Form()] = "",
        write_confirmation: Annotated[str, Form()] = "",
    ) -> RedirectResponse:
        project = attached_project(project_id, suite_id, profile_id)
        try:
            selection = catalog.resolve(project.origin, suite_id, profile_id, test_id or None)
        except CatalogError as error:
            raise HTTPException(status_code=422, detail=str(error)) from None
        if selection.requires_write_confirmation and write_confirmation != "yes":
            raise HTTPException(status_code=422, detail="Confirm the approved beta write window.")
        return submit_selection(request, project, selection)

    def submit_selection(
        request: Request, project: Project, selection, *, profile_operation: str | None = None,
    ) -> RedirectResponse:
        worker = request.app.state.run_worker
        if worker is None:
            raise HTTPException(status_code=503, detail="Run worker is unavailable.")
        try:
            if profile_operation is None:
                artifact_id = worker.submit(project, selection)
            else:
                artifact_id = worker.submit(project, selection, profile_operation=profile_operation)
        except (OSError, sqlite3.Error):
            raise HTTPException(status_code=503, detail="Run could not be saved.") from None
        if artifact_id is None:
            raise HTTPException(status_code=409, detail="A run is already active.")
        return RedirectResponse(
            request.url_for("run_status", artifact_id=artifact_id), status_code=303
        )

    def run_page(
        request: Request,
        run,
        *,
        repeat_selection=None,
        repeat_sha256: str | None = None,
        repeat_exact_available: bool = False,
        repeat_state_check: bool = False,
        repeat_error: str | None = None,
        repeat_unavailable: str | None = None,
        repeat_fallback=None,
        repeat_fallback_sha256: str | None = None,
        repeat_choose_url: str | None = None,
        status_code: int = 200,
    ) -> HTMLResponse:
        return templates.TemplateResponse(
            request=request,
            name="run_status.html",
            context={
                "run": run,
                "details": build_run_details(run, application.state.runs_root),
                "repeat_selection": repeat_selection,
                "repeat_sha256": repeat_sha256,
                "repeat_exact_available": repeat_exact_available,
                "repeat_state_check": repeat_state_check,
                "repeat_error": repeat_error,
                "repeat_unavailable": repeat_unavailable,
                "repeat_fallback": repeat_fallback,
                "repeat_fallback_sha256": repeat_fallback_sha256,
                "repeat_choose_url": repeat_choose_url,
            },
            status_code=status_code,
        )

    def repeat_selection_for(run):
        project = attached_project(
            run.snapshot.project.id, run.snapshot.suite_id, run.snapshot.profile_id
        )
        whole_suite = catalog.resolve(
            project.origin,
            run.snapshot.suite_id,
            run.snapshot.profile_id,
        )
        digest = (
            hashlib.sha256(whole_suite.suite_bytes).hexdigest()
            if whole_suite.suite_bytes is not None
            else None
        )
        if run.snapshot.test_id is None:
            return project, whole_suite, digest, None
        selected_preview = next(
            (test for test in whole_suite.tests if test.id == run.snapshot.test_id), None
        )
        if selected_preview is None:
            return project, None, digest, whole_suite
        selection = replace(
            whole_suite,
            test_id=run.snapshot.test_id,
            tests=(selected_preview,),
        )
        return project, selection, digest, None

    def project_selection_url(request: Request, run) -> str | None:
        if projects.get(run.snapshot.project.id) is None:
            return None
        return str(request.url_for("project_detail", project_id=run.snapshot.project.id))

    def current_suite_selection_url(request: Request, run) -> str:
        return str(
            request.url_for(
                "suite_detail",
                project_id=run.snapshot.project.id,
                suite_id=run.snapshot.suite_id,
                profile_id=run.snapshot.profile_id,
            )
        )

    @application.get("/runs/{artifact_id}", response_class=HTMLResponse, name="run_status")
    def run_status(request: Request, artifact_id: str) -> HTMLResponse:
        run = projects.get_run(artifact_id)
        if run is None:
            raise HTTPException(status_code=404, detail="Run not found.")
        if run.snapshot.mode in PROFILE_MODES:
            return templates.TemplateResponse(
                request=request,
                name="profile_status.html",
                context={"run": run, "reason": profile_reason(run.reason) or safe_reason(run.reason),
                         "readiness": readiness(request)},
            )
        if run.status not in {"queued", "running"}:
            try:
                _, selection, digest, fallback = repeat_selection_for(run)
            except HTTPException:
                return run_page(
                    request,
                    run,
                    repeat_unavailable="The saved suite is no longer attached to this project.",
                    repeat_choose_url=project_selection_url(request, run),
                )
            except CatalogError as error:
                return run_page(
                    request,
                    run,
                    repeat_unavailable=str(error),
                    repeat_choose_url=project_selection_url(request, run),
                )
            if fallback is not None:
                return run_page(
                    request,
                    run,
                    repeat_unavailable="The saved test is no longer available in the current suite.",
                    repeat_fallback=fallback,
                    repeat_fallback_sha256=digest,
                    repeat_choose_url=current_suite_selection_url(request, run),
                )
            return run_page(
                request,
                run,
                repeat_selection=selection,
                repeat_sha256=digest,
                repeat_exact_available=(
                    selection.kind == "yaml"
                    and digest is not None
                    and digest == run.snapshot.suite_sha256
                ),
                repeat_state_check=(
                    selection.requires_write_confirmation
                    and run.status in {"failed", "blocked", "interrupted"}
                ),
            )
        return run_page(request, run)

    @application.post("/runs/{artifact_id}/repeat", name="repeat_run")
    def repeat_run(
        request: Request,
        artifact_id: str,
        mode: Annotated[str, Form()] = "",
        suite_sha256: Annotated[str, Form()] = "",
        write_confirmation: Annotated[str, Form()] = "",
        state_checked: Annotated[str, Form()] = "",
    ) -> Response:
        run = projects.get_run(artifact_id)
        if run is None:
            raise HTTPException(status_code=404, detail="Run not found.")
        if run.snapshot.mode in PROFILE_MODES:
            raise HTTPException(status_code=422, detail="Choose login or preflight from the attached beta suite.")
        if run.status in {"queued", "running"}:
            raise HTTPException(status_code=409, detail="An active run cannot be repeated.")
        try:
            project, selection, current_sha256, fallback = repeat_selection_for(run)
        except HTTPException:
            return run_page(
                request,
                run,
                repeat_unavailable="The saved suite is no longer attached to this project.",
                repeat_error="Choose an attached suite before repeating this run.",
                repeat_choose_url=project_selection_url(request, run),
                status_code=409,
            )
        except CatalogError as error:
            return run_page(
                request,
                run,
                repeat_unavailable=str(error),
                repeat_error="The current suite is unavailable. Refresh after restoring it.",
                repeat_choose_url=project_selection_url(request, run),
                status_code=409,
            )
        if fallback is not None:
            return run_page(
                request,
                run,
                repeat_unavailable="The saved test is no longer available in the current suite.",
                repeat_error="Choose a test or the whole current suite from the selection page.",
                repeat_fallback=fallback,
                repeat_fallback_sha256=current_sha256,
                repeat_choose_url=current_suite_selection_url(request, run),
                status_code=409,
            )

        if selection.kind == "beta":
            if mode != "current" or suite_sha256:
                raise HTTPException(status_code=422, detail="Fixed beta suites use current version only.")
            if selection.requires_write_confirmation and write_confirmation != "yes":
                raise HTTPException(status_code=422, detail="Confirm the approved beta write window.")
            if (
                selection.requires_write_confirmation
                and run.status in {"failed", "blocked", "interrupted"}
                and state_checked != "yes"
            ):
                raise HTTPException(status_code=422, detail="Confirm that beta state was checked.")
        else:
            if not current_sha256 or suite_sha256 != current_sha256:
                return run_page(
                    request,
                    run,
                    repeat_selection=selection,
                    repeat_sha256=current_sha256,
                    repeat_exact_available=(run.snapshot.suite_sha256 == current_sha256),
                    repeat_error="The suite changed since this choice was shown. Review the current hash and choose again.",
                    status_code=409,
                )
            if mode == "exact":
                if run.snapshot.suite_sha256 != current_sha256:
                    return run_page(
                        request,
                        run,
                        repeat_selection=selection,
                        repeat_sha256=current_sha256,
                        repeat_error="The original suite version is unavailable. Choose the current version to continue.",
                        status_code=409,
                    )
            elif mode != "current":
                raise HTTPException(status_code=422, detail="Choose exact or current suite version.")

        return submit_selection(request, project, selection)

    @application.post("/projects/{project_id}/rename", name="rename_project")
    def rename_project(
        request: Request, project_id: int, name: Annotated[str, Form()] = ""
    ) -> Response:
        try:
            project = projects.rename(project_id, name)
        except ValueError as error:
            project = projects.get(project_id)
            if project is None:
                raise HTTPException(status_code=404, detail="Project not found") from None
            return templates.TemplateResponse(
                request=request,
                name="product_detail.html",
                context=project_context(project, error=str(error)),
                status_code=422,
            )
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        return RedirectResponse(
            request.url_for("project_detail", project_id=project_id), status_code=303
        )

    return application
