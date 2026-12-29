"""FastAPI server for DigiPrint Host (auth, upload, color analysis, preview, print, host panel)."""

from __future__ import annotations

import logging
import sys
import threading
import time
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pymupdf as fitz  # PyMuPDF
from fastapi import Cookie, Depends, FastAPI, File, Form, Header, HTTPException, Request, Response, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from host.autostart import is_autostart_enabled, set_autostart
from host.cleanup import TempReaper, delete_job_dir, schedule_job_cleanup, wipe_directory_contents
from host.color_detector import analyze_pdf_color, evaluate_color_for_selection
from host.config import HostConfigManager
from host.converter import ConversionError, convert_to_pdf, get_converter_capabilities
from host.firewall import ensure_firewall_rule_elevated, get_firewall_status
from host.logger import PrintLogEntry, PrivacyAppLogger, RedactedPrintLogger
from host.pdf_processor import PrintBakeOptions, bake_print_pdf, parse_page_range
from host.queue_setup import get_queue_setup_state, setup_dual_queues
from host.system_tuning import apply_power_fixes, build_font_notice, get_font_status, get_power_status
from host.printer_service import (
    PrintExecutionError,
    PrinterService,
    find_sumatra_exe,
    get_printer_status,
    list_windows_printers,
)
from shared.constants import APP_NAME, SUPPORTED_EXTENSIONS
from shared.network_utils import get_active_windows_network_profile, get_network_info
from shared.security import AuthRateLimiter, generate_token, is_admin

_LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}


def resolve_web_ui_dir() -> Path:
    """Resolve host/web_ui directory in both source and PyInstaller frozen builds."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidate = Path(meipass) / "host" / "web_ui"
        if candidate.exists():
            return candidate
    if getattr(sys, "frozen", False):
        candidate = Path(sys.executable).resolve().parent / "host" / "web_ui"
        if candidate.exists():
            return candidate
    return Path(__file__).resolve().parent / "web_ui"


@dataclass
class SessionRecord:
    session_id: str
    token: str
    username: str
    client_name: str
    client_ip: str
    created_at: float


@dataclass
class JobRecord:
    job_id: str
    owner_session_id: str
    client_ip: str
    client_name: str
    file_ext: str
    original_filename: str  # Kept only in memory; logged solely if log_filenames=True
    job_dir: Path
    normalized_pdf_path: Path
    analysis: dict[str, Any]
    created_at: float = field(default_factory=time.time)


class LoginRequest(BaseModel):
    username: str
    password: str
    client_name: str = ""


class ExchangeRequest(BaseModel):
    code: str


class PrintJobRequest(BaseModel):
    paper_size: str = "A4"
    color_mode: str = "auto"  # auto | color | bw
    copies: int = Field(default=1, ge=1, le=99)
    collate: bool = True
    page_range: str = "all"
    odd_even: str = "all"
    orientation: str = "auto"
    margin_mode: str = "normal"
    margin_mm: float = 12.7
    scale_mode: str = "fit"
    client_name: str = ""


class HostSettingsUpdate(BaseModel):
    host_ip: str | None = None
    port: int | None = Field(default=None, ge=1024, le=65535)
    color_queue: str | None = None
    bw_queue: str | None = None
    dry_run: bool | None = None
    autostart: bool | None = None
    log_filenames: bool | None = None
    max_upload_mb: int | None = Field(default=None, ge=5, le=500)


class HostCredentialsUpdate(BaseModel):
    username: str
    password: str


class TestQueueRequest(BaseModel):
    queue_name: str


class QueueSetupRequest(BaseModel):
    source_printer: str


class HostAppContext:
    """Holds runtime services and state for the FastAPI server."""

    def __init__(
        self,
        data_dir: str | Path | None = None,
        *,
        enable_reaper: bool = True,
    ) -> None:
        self.config_mgr = HostConfigManager(data_dir=data_dir)
        self.config_mgr.ensure_dirs()
        wipe_directory_contents(self.config_mgr.temp_dir)

        self.print_logger = RedactedPrintLogger(
            self.config_mgr.logs_dir,
            log_filenames_getter=lambda: self.config_mgr.get().log_filenames,
        )
        self.app_logger = PrivacyAppLogger(
            self.config_mgr.logs_dir,
            log_filenames_getter=lambda: self.config_mgr.get().log_filenames,
        )
        self.printer_service = PrinterService(self.config_mgr.dry_run_dir)
        self.rate_limiter = AuthRateLimiter()
        self.reaper = TempReaper(self.config_mgr.temp_dir)
        self._enable_reaper = enable_reaper
        # Watch folder for "Print to PDF" jobs (Ctrl+P workflow)
        from host.print_watcher import PrintWatcher

        self.watch_dir = self.config_mgr.data_dir / "watch_spool"
        self.print_watcher = PrintWatcher(self.watch_dir, self._handle_watch_file, self.app_logger)

        self._state_lock = threading.RLock()
        self._sessions: dict[str, SessionRecord] = {}
        self._jobs: dict[str, JobRecord] = {}
        # One-time 30-second bootstrap codes for Client Launcher -> WebView handoff
        self._bootstrap_codes: dict[str, tuple[str, float]] = {}

    def _handle_watch_file(self, file_path: Path) -> None:
        """Process file dropped into the watch folder."""
        self.app_logger.info(f"Processing watched file: {file_path.name}")
        # Here we could trigger a print job directly if we knew the session/client.
        # For now, log and keep track. In the full implementation, we'll need to auth it.
        pass

    def start(self) -> None:
        wipe_directory_contents(self.config_mgr.temp_dir)
        if self._enable_reaper:
            self.reaper.start()
        self.print_watcher.start()
        self.app_logger.info("DigiPrint-Host server started")

    def shutdown(self) -> None:
        if self._enable_reaper:
            self.reaper.stop()
        self.print_watcher.stop()
        with self._state_lock:
            self._jobs.clear()
        wipe_directory_contents(self.config_mgr.temp_dir)
        self.app_logger.info("DigiPrint-Host server stopped and temp wiped")
        self.app_logger.close()

    def create_session(self, username: str, client_name: str, client_ip: str) -> SessionRecord:
        token = generate_token(32)
        rec = SessionRecord(
            session_id=uuid.uuid4().hex,
            token=token,
            username=username,
            client_name=client_name.strip() or client_ip,
            client_ip=client_ip,
            created_at=time.time(),
        )
        with self._state_lock:
            self._sessions[token] = rec
        return rec

    def get_session(self, token: str | None) -> SessionRecord | None:
        if not token:
            return None
        with self._state_lock:
            return self._sessions.get(token)

    def revoke_session(self, token: str | None) -> None:
        if not token:
            return
        with self._state_lock:
            self._sessions.pop(token, None)

    def create_bootstrap_code(self, token: str, ttl_seconds: float = 30.0) -> str:
        code = generate_token(24)
        expires_at = time.monotonic() + ttl_seconds
        with self._state_lock:
            now = time.monotonic()
            expired = [k for k, (_, exp) in self._bootstrap_codes.items() if exp <= now]
            for k in expired:
                self._bootstrap_codes.pop(k, None)
            self._bootstrap_codes[code] = (token, expires_at)
        return code

    def consume_bootstrap_code(self, code: str) -> SessionRecord | None:
        if not code:
            return None
        with self._state_lock:
            entry = self._bootstrap_codes.pop(code.strip(), None)
            if not entry:
                return None
            token, expires_at = entry
            if time.monotonic() > expires_at:
                return None
            return self._sessions.get(token)

    def add_job(self, job: JobRecord) -> None:
        with self._state_lock:
            self._jobs[job.job_id] = job

    def get_job_for_session(self, job_id: str, session: SessionRecord) -> JobRecord:
        with self._state_lock:
            job = self._jobs.get(job_id)
            if not job:
                raise HTTPException(status_code=404, detail="Print job not found or expired.")
            if job.owner_session_id != session.session_id:
                raise HTTPException(status_code=403, detail="Access denied to another user's print job.")
            if not job.normalized_pdf_path.exists():
                self._jobs.pop(job_id, None)
                raise HTTPException(status_code=404, detail="Print job files have expired.")
            return job

    def pop_job(self, job_id: str) -> JobRecord | None:
        with self._state_lock:
            return self._jobs.pop(job_id, None)


def _client_ip_from_request(request: Request) -> str:
    if request.client and request.client.host:
        return str(request.client.host)
    return "unknown"


def _aggregate_printer_status(cfg_dict: dict[str, Any]) -> dict[str, Any]:
    color_q = cfg_dict.get("color_queue") or ""
    bw_q = cfg_dict.get("bw_queue") or ""
    dry_run = bool(cfg_dict.get("dry_run", False))

    color_status = get_printer_status(color_q) if color_q else {
        "printer_name": "",
        "exists": False,
        "is_ready": False,
        "state": "Not Configured",
        "jobs_pending": 0,
        "flags": ["Not Configured"],
    }
    bw_status = get_printer_status(bw_q) if bw_q else {
        "printer_name": "",
        "exists": False,
        "is_ready": False,
        "state": "Not Configured",
        "jobs_pending": 0,
        "flags": ["Not Configured"],
    }

    any_configured = bool(color_q or bw_q)
    overall_ready = dry_run or (
        any_configured
        and (not color_q or color_status["is_ready"])
        and (not bw_q or bw_status["is_ready"])
    )

    if dry_run:
        headline = "Dry-Run Active (Simulated Ready)"
    elif not any_configured:
        headline = "Printer Queues Not Configured"
    elif overall_ready:
        pending = max(color_status.get("jobs_pending", 0), bw_status.get("jobs_pending", 0))
        headline = f"Printer Ready ({pending} pending)" if pending else "Printer Ready"
    else:
        bad_states = [
            s["state"]
            for s in (color_status, bw_status)
            if s.get("printer_name") and not s.get("is_ready")
        ]
        headline = f"Printer Alert: {', '.join(bad_states) or 'Offline'}"

    return {
        "is_ready": overall_ready,
        "headline": headline,
        "dry_run": dry_run,
        "sumatra_installed": find_sumatra_exe() is not None,
        "color_queue": color_status,
        "bw_queue": bw_status,
    }


def _configure_uvicorn_privacy() -> None:
    """Prevent Uvicorn access logs from emitting sensitive query tokens or details."""
    for logger_name in ("uvicorn.access", "uvicorn.error"):
        uv_logger = logging.getLogger(logger_name)
        uv_logger.setLevel(logging.WARNING)


def create_app(context: HostAppContext | None = None) -> FastAPI:
    """Create and configure the DigiPrint-Host FastAPI application."""
    _configure_uvicorn_privacy()
    ctx = context or HostAppContext()
    web_ui_dir = resolve_web_ui_dir()

    @asynccontextmanager
    async def _lifespan(_app: FastAPI):
        ctx.start()
        try:
            yield
        finally:
            ctx.shutdown()

    app = FastAPI(
        title=APP_NAME,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=_lifespan,
    )
    app.state.ctx = ctx

    def require_loopback(request: Request) -> None:
        host = _client_ip_from_request(request)
        if host not in _LOOPBACK_HOSTS:
            raise HTTPException(
                status_code=403,
                detail="Host Control Panel is only accessible locally on the Host PC.",
            )

    def require_auth(
        authorization: str | None = Header(default=None),
        dp_session: str | None = Cookie(default=None),
    ) -> SessionRecord:
        token: str | None = None
        if authorization and authorization.lower().startswith("bearer "):
            token = authorization[7:].strip()
        elif dp_session:
            token = dp_session.strip()

        session = ctx.get_session(token)
        if not session:
            raise HTTPException(status_code=401, detail="Authentication required.")
        return session

    # ---------------- Public Minimal Health ----------------

    @app.get("/api/health")
    def api_health() -> dict[str, str]:
        return {"app": "DigiPrint", "status": "ok"}

    # ---------------- Auth Endpoints ----------------

    @app.post("/api/auth/login")
    def api_login(payload: LoginRequest, request: Request, response: Response) -> dict[str, Any]:
        client_ip = _client_ip_from_request(request)
        locked, remaining = ctx.rate_limiter.is_locked(client_ip)
        if locked:
            raise HTTPException(
                status_code=429,
                detail=f"Too many failed login attempts. Try again in {remaining}s.",
            )

        if not ctx.config_mgr.has_credentials():
            raise HTTPException(
                status_code=503,
                detail="Host credentials are not configured yet on the Host PC.",
            )

        if not ctx.config_mgr.verify_credentials(payload.username, payload.password):
            now_locked, lock_sec = ctx.rate_limiter.record_failure(client_ip)
            ctx.app_logger.warning(f"Failed login attempt from {client_ip}")
            if now_locked:
                raise HTTPException(
                    status_code=429,
                    detail=f"Too many failed login attempts. IP locked for {lock_sec}s.",
                )
            raise HTTPException(status_code=401, detail="Invalid username or password.")

        ctx.rate_limiter.record_success(client_ip)
        session = ctx.create_session(payload.username.strip(), payload.client_name, client_ip)
        response.set_cookie(
            key="dp_session",
            value=session.token,
            httponly=True,
            samesite="lax",
        )
        ctx.app_logger.info(f"Authenticated client '{session.client_name}' from {client_ip}")
        return {
            "token": session.token,
            "username": session.username,
            "client_name": session.client_name,
        }

    @app.post("/api/auth/bootstrap")
    def api_create_bootstrap(session: SessionRecord = Depends(require_auth)) -> dict[str, str]:
        code = ctx.create_bootstrap_code(session.token)
        return {"code": code}

    @app.post("/api/auth/exchange")
    def api_exchange_bootstrap(payload: ExchangeRequest, response: Response) -> dict[str, Any]:
        session = ctx.consume_bootstrap_code(payload.code)
        if not session:
            raise HTTPException(status_code=401, detail="Bootstrap code invalid or expired.")
        response.set_cookie(
            key="dp_session",
            value=session.token,
            httponly=True,
            samesite="lax",
        )
        return {
            "token": session.token,
            "username": session.username,
            "client_name": session.client_name,
        }

    @app.post("/api/auth/logout")
    def api_logout(
        response: Response,
        authorization: str | None = Header(default=None),
        dp_session: str | None = Cookie(default=None),
    ) -> dict[str, str]:
        token = None
        if authorization and authorization.lower().startswith("bearer "):
            token = authorization[7:].strip()
        elif dp_session:
            token = dp_session.strip()
        ctx.revoke_session(token)
        response.delete_cookie("dp_session")
        return {"status": "logged_out"}

    # ---------------- Client UI & Print Endpoints ----------------

    @app.get("/", response_class=HTMLResponse)
    def serve_client_ui() -> HTMLResponse:
        html_path = web_ui_dir / "client_print.html"
        if not html_path.exists():
            raise HTTPException(status_code=404, detail="Client Print UI not found.")
        return HTMLResponse(content=html_path.read_text(encoding="utf-8"))

    @app.get("/api/test")
    def api_connection_test(session: SessionRecord = Depends(require_auth)) -> dict[str, Any]:
        cfg = ctx.config_mgr.get().to_public_dict()
        printer = _aggregate_printer_status(cfg)
        return {
            "app": "DigiPrint",
            "reachable": True,
            "auth_ok": True,
            "username": session.username,
            "client_name": session.client_name,
            "printer": printer,
        }

    @app.get("/api/printer/status")
    def api_printer_status(_: SessionRecord = Depends(require_auth)) -> dict[str, Any]:
        cfg = ctx.config_mgr.get().to_public_dict()
        return _aggregate_printer_status(cfg)

    @app.post("/api/upload")
    async def api_upload_document(
        request: Request,
        file: UploadFile = File(...),
        client_name: str = Form(default=""),
        session: SessionRecord = Depends(require_auth),
    ) -> dict[str, Any]:
        raw_name = file.filename or "document.pdf"
        ext = Path(raw_name).suffix.lower()
        if ext not in SUPPORTED_EXTENSIONS:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported file type '{ext or 'unknown'}'.",
            )

        cfg = ctx.config_mgr.get()
        max_bytes = cfg.max_upload_mb * 1024 * 1024
        content = await file.read()
        if not content:
            raise HTTPException(status_code=400, detail="Uploaded file is empty.")
        if len(content) > max_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"File exceeds maximum allowed size ({cfg.max_upload_mb} MB).",
            )

        job_id = uuid.uuid4().hex
        job_dir = ctx.config_mgr.temp_dir / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        src_path = job_dir / f"source{ext}"
        norm_pdf_path = job_dir / "normalized.pdf"

        try:
            src_path.write_bytes(content)
            convert_to_pdf(src_path, norm_pdf_path)
            analysis = analyze_pdf_color(norm_pdf_path)
            analysis["font_notice"] = build_font_notice(ext, get_font_status()["missing"])
        except ConversionError as exc:
            delete_job_dir(job_dir)
            ctx.app_logger.warning(f"Conversion failed for job {job_id} ({ext}): {exc}")
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except Exception as exc:
            delete_job_dir(job_dir)
            ctx.app_logger.error(f"Unexpected upload processing error for job {job_id}: {exc}")
            raise HTTPException(status_code=500, detail="Failed to analyze uploaded file.") from exc
        finally:
            # Remove raw source right after normalization if different from normalized.pdf
            if src_path.exists() and src_path.resolve() != norm_pdf_path.resolve():
                src_path.unlink(missing_ok=True)

        effective_client_name = client_name.strip() or session.client_name
        job = JobRecord(
            job_id=job_id,
            owner_session_id=session.session_id,
            client_ip=_client_ip_from_request(request),
            client_name=effective_client_name,
            file_ext=ext,
            original_filename=raw_name,
            job_dir=job_dir,
            normalized_pdf_path=norm_pdf_path,
            analysis=analysis,
        )
        ctx.add_job(job)
        ctx.app_logger.info(
            f"Prepared job {job_id} ({ext}, {analysis['total_pages']} pages, rec={analysis['recommended_mode']})",
            filename=raw_name,
        )

        return {
            "job_id": job_id,
            "file_ext": ext,
            "analysis": analysis,
            "printer": _aggregate_printer_status(cfg.to_public_dict()),
        }

    @app.get("/api/jobs/{job_id}")
    def api_get_job(job_id: str, session: SessionRecord = Depends(require_auth)) -> dict[str, Any]:
        job = ctx.get_job_for_session(job_id, session)
        cfg = ctx.config_mgr.get().to_public_dict()
        return {
            "job_id": job.job_id,
            "file_ext": job.file_ext,
            "analysis": job.analysis,
            "printer": _aggregate_printer_status(cfg),
        }

    @app.get("/api/jobs/{job_id}/preview/{page}")
    def api_preview_page(
        job_id: str,
        page: int,
        width: int = 760,
        session: SessionRecord = Depends(require_auth),
    ) -> Response:
        job = ctx.get_job_for_session(job_id, session)
        safe_width = max(120, min(1400, int(width)))
        try:
            with fitz.open(job.normalized_pdf_path) as doc:
                if page < 1 or page > doc.page_count:
                    raise HTTPException(status_code=404, detail="Requested page out of range.")
                pdf_page = doc.load_page(page - 1)
                zoom = max(0.2, min(3.0, safe_width / max(float(pdf_page.rect.width), 1.0)))
                pix = pdf_page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
                png_bytes = pix.tobytes("png")
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Preview render failed: {exc}") from exc

        return Response(
            content=png_bytes,
            media_type="image/png",
            headers={"Cache-Control": "no-store"},
        )

    @app.post("/api/jobs/{job_id}/print")
    def api_print_job(
        job_id: str,
        payload: PrintJobRequest,
        session: SessionRecord = Depends(require_auth),
    ) -> dict[str, Any]:
        job = ctx.get_job_for_session(job_id, session)
        cfg = ctx.config_mgr.get()

        total_pages = int(job.analysis["total_pages"])
        color_pages = list(job.analysis.get("color_pages") or [])

        try:
            selected_pages = parse_page_range(
                payload.page_range, total_pages, odd_even=payload.odd_even
            )
            bake_opts = PrintBakeOptions(
                paper_size=payload.paper_size,
                page_range=payload.page_range,
                odd_even=payload.odd_even,
                orientation=payload.orientation,
                margin_mode=payload.margin_mode,
                margin_mm=payload.margin_mm,
                scale_mode=payload.scale_mode,
            )
            baked_path = job.job_dir / "baked_print.pdf"
            bake_res = bake_print_pdf(job.normalized_pdf_path, baked_path, bake_opts)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        color_eval = evaluate_color_for_selection(
            color_pages, selected_pages, requested_mode=payload.color_mode
        )
        effective_color = color_eval["effective_color_mode"]
        decision_source = color_eval["color_decision_source"]
        target_queue = cfg.color_queue if effective_color == "color" else cfg.bw_queue

        client_label = payload.client_name.strip() or job.client_name
        total_sheets = bake_res.output_page_count * payload.copies

        try:
            dispatch = ctx.printer_service.print_pdf(
                baked_path,
                target_queue,
                copies=payload.copies,
                collate=payload.collate,
                dry_run=cfg.dry_run,
                job_id=job_id,
            )
            status_label = "Dry-Run Simulated" if dispatch.dry_run else "Printed"
        except PrintExecutionError as exc:
            ctx.print_logger.log_print(
                PrintLogEntry(
                    client_name=client_label,
                    client_ip=job.client_ip,
                    file_ext=job.file_ext,
                    paper_size=bake_res.paper_size,
                    effective_color_mode=effective_color,
                    color_decision_source=decision_source,
                    page_count=bake_res.output_page_count,
                    copies=payload.copies,
                    total_sheets=total_sheets,
                    status="Failed",
                    original_filename=job.original_filename,
                )
            )
            ctx.app_logger.error(f"Print failed for job {job_id}: {exc}")
            raise HTTPException(status_code=500, detail=str(exc)) from exc

        ctx.print_logger.log_print(
            PrintLogEntry(
                client_name=client_label,
                client_ip=job.client_ip,
                file_ext=job.file_ext,
                paper_size=bake_res.paper_size,
                effective_color_mode=effective_color,
                color_decision_source=decision_source,
                page_count=bake_res.output_page_count,
                copies=payload.copies,
                total_sheets=total_sheets,
                status=status_label,
                original_filename=job.original_filename,
            )
        )
        ctx.app_logger.info(
            f"Dispatched job {job_id} ({status_label}, {effective_color}/{decision_source}, {total_sheets} sheets)",
            filename=job.original_filename,
        )

        # Pop from active map and wipe temp files within 3 seconds
        ctx.pop_job(job_id)
        schedule_job_cleanup(job.job_dir)

        return {
            "status": status_label,
            "effective_color_mode": effective_color,
            "color_decision_source": decision_source,
            "queue_name": dispatch.queue_name,
            "page_count": bake_res.output_page_count,
            "copies": payload.copies,
            "total_sheets": total_sheets,
            "dry_run": dispatch.dry_run,
            "message": dispatch.message,
            "cleanup_scheduled": True,
        }

    @app.delete("/api/jobs/{job_id}")
    def api_delete_job(job_id: str, session: SessionRecord = Depends(require_auth)) -> dict[str, str]:
        job = ctx.get_job_for_session(job_id, session)
        ctx.pop_job(job_id)
        delete_job_dir(job.job_dir)
        return {"status": "deleted"}

    # ---------------- Host Control Panel Endpoints (Loopback Only) ----------------

    @app.get("/host", response_class=HTMLResponse, dependencies=[Depends(require_loopback)])
    def serve_host_panel() -> HTMLResponse:
        html_path = web_ui_dir / "host_panel.html"
        if not html_path.exists():
            raise HTTPException(status_code=404, detail="Host Panel UI not found.")
        return HTMLResponse(content=html_path.read_text(encoding="utf-8"))

    @app.get("/api/host/state", dependencies=[Depends(require_loopback)])
    def api_host_state() -> dict[str, Any]:
        cfg = ctx.config_mgr.get().to_public_dict()
        net_info = get_network_info()
        net_profile = get_active_windows_network_profile()
        fw = get_firewall_status(int(cfg["port"]))
        printers = list_windows_printers()
        printer_health = _aggregate_printer_status(cfg)
        sumatra = find_sumatra_exe()

        return {
            "config": cfg,
            "is_admin": is_admin(),
            "network_info": net_info,
            "network_profile": net_profile,
            "firewall": fw,
            "autostart_enabled": is_autostart_enabled(),
            "printers": printers,
            "printer_health": printer_health,
            "converter_capabilities": get_converter_capabilities(),
            "sumatra_path": str(sumatra) if sumatra else None,
            "queue_setup": get_queue_setup_state(printers),
            "power": get_power_status(),
            "font_status": get_font_status(),
            "recent_prints": ctx.print_logger.read_recent(limit=100),
            "app_logs": ctx.app_logger.get_recent_lines(),
        }

    @app.post("/api/host/settings", dependencies=[Depends(require_loopback)])
    def api_host_update_settings(payload: HostSettingsUpdate) -> dict[str, Any]:
        updates = payload.model_dump(exclude_none=True)
        autostart_msg = None
        if "autostart" in updates:
            ok, msg = set_autostart(bool(updates["autostart"]))
            autostart_msg = msg
            if not ok:
                updates.pop("autostart", None)

        updated = ctx.config_mgr.update(**updates)
        ctx.app_logger.info("Host settings updated via Host Control Panel")
        return {
            "config": updated.to_public_dict(),
            "autostart_message": autostart_msg,
        }

    @app.post("/api/host/credentials", dependencies=[Depends(require_loopback)])
    def api_host_update_credentials(payload: HostCredentialsUpdate) -> dict[str, Any]:
        try:
            updated = ctx.config_mgr.set_credentials(payload.username, payload.password)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        ctx.app_logger.info("Host access credentials updated")
        return {"config": updated.to_public_dict(), "message": "Credentials saved securely (scrypt)."}

    @app.post("/api/host/firewall", dependencies=[Depends(require_loopback)])
    def api_host_apply_firewall() -> dict[str, Any]:
        port = ctx.config_mgr.get().port
        ok, msg = ensure_firewall_rule_elevated(port)
        return {"ok": ok, "message": msg, "firewall": get_firewall_status(port)}

    @app.post("/api/host/power-fix", dependencies=[Depends(require_loopback)])
    def api_host_power_fix() -> dict[str, Any]:
        result = apply_power_fixes()
        ctx.app_logger.info(f"Power fix requested via Host Control Panel (ok={result['ok']})")
        return result

    @app.post("/api/host/queue-setup", dependencies=[Depends(require_loopback)])
    def api_host_queue_setup(payload: QueueSetupRequest) -> dict[str, Any]:
        result = setup_dual_queues(payload.source_printer)
        if result["ok"]:
            ctx.config_mgr.update(color_queue=result["color_queue"], bw_queue=result["bw_queue"])
        ctx.app_logger.info(f"Dual queue setup requested via Host Control Panel (ok={result['ok']})")
        return result

    @app.post("/api/host/test-queue", dependencies=[Depends(require_loopback)])
    def api_host_test_queue(payload: TestQueueRequest) -> dict[str, Any]:
        return get_printer_status(payload.queue_name)

    @app.post("/api/host/dry-run/clear", dependencies=[Depends(require_loopback)])
    def api_host_clear_dry_run() -> dict[str, Any]:
        removed = wipe_directory_contents(ctx.config_mgr.dry_run_dir)
        return {"removed": removed}

    from host.support import register_support_routes

    register_support_routes(app, ctx, require_auth, _client_ip_from_request)

    @app.exception_handler(Exception)
    async def safe_global_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
        # Never leak raw exception internals or filenames
        ctx.app_logger.error(f"Unhandled server error: {type(exc).__name__}")
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error while processing request."},
        )

    return app
