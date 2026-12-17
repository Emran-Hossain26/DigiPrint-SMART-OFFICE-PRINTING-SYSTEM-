# Preview & Verify DigiPrint Standalone HTML UIs

## Option 1 — Standalone Browser Mockup Mode (No Server Needed)
Open any of these files directly in Microsoft Edge / Chrome with `?demo=1`:
- **Client Print UI:** `file:///D:/Help%20me%20emran/host/web_ui/client_print.html?demo=1`
- **Host Control Panel UI:** `file:///D:/Help%20me%20emran/host/web_ui/host_panel.html?demo=1`
- **Client Setup UI:** `file:///D:/Help%20me%20emran/client/ui/setup_panel.html?demo=1`

## Option 2 — Live Local FastAPI Server Preview (Dry-Run Safe)
Run from `D:\Help me emran`:
```powershell
python -c "import uvicorn; from host.server import create_app, HostAppContext; ctx = HostAppContext(); ctx.config_mgr.has_credentials() or ctx.config_mgr.set_credentials('hrprint', 'DigiPrint123'); ctx.config_mgr.update(dry_run=True); uvicorn.run(create_app(ctx), host='127.0.0.1', port=5050)"
```
Then open:
- Client Print UI: `http://127.0.0.1:5050/`
- Host Control Panel: `http://127.0.0.1:5050/host`
