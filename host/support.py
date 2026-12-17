"""Support routes: update check/install, user registration, feedback (all forwarded to the creator console)."""

from __future__ import annotations

import os
import socket
import threading
import time
from typing import Any, Callable

import httpx
from fastapi import Cookie, Depends, FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field

from shared import telemetry, updater

_LOOPBACK = {"127.0.0.1", "::1", "localhost", "testclient"}


class SupportFeedback(BaseModel):
    kind: str = Field(pattern=r"^(feedback|rating|bug|report)$")
    rating: int = Field(default=0, ge=0, le=5)
    message: str = Field(default="", max_length=4000)
    name: str = Field(default="", max_length=100)
    email: str = Field(default="", max_length=254)


class TelemetryBody(BaseModel):
    enabled: bool


class SupportRegister(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(max_length=254)
    organization: str = Field(default="", max_length=120)
    phone: str = Field(default="", max_length=32)
    newsletter: bool = False


def register_support_routes(
    app: FastAPI,
    ctx: Any,
    require_auth: Callable[..., Any],
    client_ip_fn: Callable[[Request], str],
    exit_fn: Callable[[], None] | None = None,
    client_factory: Callable[..., Any] | None = None,
) -> None:
    state: dict[str, Any] = {"stage": "idle", "percent": 0, "error": "", "info": None, "checked": 0.0}
    lock = threading.Lock()

    def loopback_only(request: Request) -> None:
        if client_ip_fn(request) not in _LOOPBACK:
            raise HTTPException(status_code=403, detail="Only available on the Host PC.")

    def user_or_loopback(
        request: Request,
        authorization: str | None = Header(default=None),
        dp_session: str | None = Cookie(default=None),
    ) -> None:
        if client_ip_fn(request) in _LOOPBACK:
            return
        token = authorization[7:].strip() if authorization and authorization.lower().startswith("bearer ") else dp_session
        if not ctx.get_session(token):
            raise HTTPException(status_code=401, detail="Authentication required.")

    def console_post(path: str, payload: dict[str, Any]) -> None:
        url, key = telemetry.load_console_settings()
        if not url:
            raise HTTPException(status_code=503, detail="Support server is not configured in this installation.")
        try:
            with (client_factory or httpx.Client)(timeout=10.0) as c:
                r = c.post(f"{url}{path}", json=payload, headers={"X-Registration-Key": key})
        except Exception:
            raise HTTPException(status_code=502, detail="Could not reach DigiSheba BD. Check the internet connection and try again.")
        if r.status_code == 422:
            try:
                d = r.json().get("detail")
            except Exception:
                d = None
            raise HTTPException(status_code=422, detail=d if isinstance(d, str) else "Please check the details you entered.")
        if r.status_code != 200:
            raise HTTPException(status_code=502, detail="DigiSheba BD could not accept this right now. Try again later.")

    def base_payload() -> dict[str, Any]:
        return {
            "install_id": telemetry.get_install_id(ctx.config_mgr.data_dir),
            "version": telemetry.APP_VERSION,
            "pc_name": socket.gethostname(),
        }

    @app.post("/api/support/feedback", dependencies=[Depends(user_or_loopback)])
    def support_feedback(body: SupportFeedback) -> dict[str, bool]:
        console_post("/api/v1/feedback", {**base_payload(), **body.model_dump(), "role": "host"})
        return {"ok": True}

    @app.post("/api/support/register", dependencies=[Depends(user_or_loopback)])
    def support_register(body: SupportRegister) -> dict[str, bool]:
        console_post("/api/v1/register", {"install_id": base_payload()["install_id"], **body.model_dump()})
        return {"ok": True}

    @app.get("/api/support/config", dependencies=[Depends(user_or_loopback)])
    def support_config() -> dict[str, Any]:
        url, _ = telemetry.load_console_settings()
        return {"enabled": bool(url), "version": telemetry.APP_VERSION}

    @app.get("/api/support/telemetry", dependencies=[Depends(loopback_only)])
    def get_telemetry() -> dict[str, bool]:
        return {"enabled": telemetry.telemetry_enabled()}

    @app.post("/api/support/telemetry", dependencies=[Depends(loopback_only)])
    def set_telemetry(body: TelemetryBody) -> dict[str, bool]:
        try:
            telemetry.set_telemetry_enabled(body.enabled)
        except OSError:
            raise HTTPException(status_code=500, detail="Could not save the privacy setting (permission).")
        return {"enabled": telemetry.telemetry_enabled()}

    @app.get("/api/support/update", dependencies=[Depends(loopback_only)])
    def support_update(force: bool = False) -> dict[str, Any]:
        with lock:
            busy = state["stage"] in ("downloading", "installing")
            if not busy and (force or time.time() - state["checked"] > 600):
                state["info"] = updater.check_update("host", telemetry.APP_VERSION)
                state["checked"] = time.time()
            info = state["info"]
        return {
            "current": telemetry.APP_VERSION,
            "available": bool(info),
            "version": info["version"] if info else "",
            "notes": info["notes"] if info else "",
            "mandatory": bool(info and info.get("mandatory")),
            "stage": state["stage"],
            "percent": state["percent"],
            "error": state["error"],
        }

    @app.post("/api/support/update/install", dependencies=[Depends(loopback_only)])
    def support_update_install() -> dict[str, bool]:
        with lock:
            info = state["info"]
            if not info:
                raise HTTPException(status_code=409, detail="No update is available.")
            if state["stage"] in ("downloading", "installing"):
                return {"ok": True}
            state.update(stage="downloading", percent=0, error="")

        def work() -> None:
            try:
                def prog(done: int, total: int) -> None:
                    state["percent"] = int(done * 100 / total) if total else 0

                path = updater.download_release(info, "host", progress=prog)
                state["stage"] = "installing"
                if not updater.launch_installer(path):
                    raise RuntimeError("Windows did not start the installer (permission declined?).")
                time.sleep(3)
                (exit_fn or (lambda: os._exit(0)))()
            except Exception as exc:  # noqa: BLE001
                state.update(stage="error", error=str(exc))

        threading.Thread(target=work, name="DigiPrintUpdate", daemon=True).start()
        return {"ok": True}
