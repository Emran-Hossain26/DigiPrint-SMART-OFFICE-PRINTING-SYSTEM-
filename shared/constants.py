"""Shared constants, paper dimensions, extensions, and thresholds."""

from __future__ import annotations

APP_NAME = "DigiPrint"
APP_TAGLINE = "SMART OFFICE PRINTING SYSTEM"
BRAND_ORG = "DIGISHEBA BD"
BRAND_ORG_URL = "https://www.digishebabd.com/"
REPO_URL = "https://github.com/Emran-Hossain26/DigiPrint-SMART-OFFICE-PRINTING-SYSTEM-"
BRAND_AUTHOR = "Md Emran Hossain"
BRAND_AUTHOR_URL = "https://emranhossain-it.vercel.app/"
APP_VERSION = "1.0.4"
# Creator console (set at build time or via console.json next to the exe; empty = disabled)
CONSOLE_URL = "https://digiprint.digishebabd.com"
CONSOLE_KEY = ""
# Ed25519 public key that verifies update installers (private key stays with the creator)
UPDATE_PUBLIC_KEY = "95rwGfPf3rCj3XBIRENpnbuZE+xXB2+zJMbl8cT0nCg="
HOST_APP_ID = "DigiPrint-Host"
CLIENT_APP_ID = "DigiPrint-Client"
FIREWALL_RULE_NAME = "DigiPrint-Host"
AUTOSTART_TASK_NAME = "DigiPrint-Host-Autostart"
HOST_MUTEX_NAME = "Global\\DigiPrint_Host_SingleInstance_Mutex"

DEFAULT_PORT = 5050
DISCOVERY_PORT = 50500   # UDP: Clients broadcast here to find the Host automatically
PORT_SCAN_LIMIT = 50
DEFAULT_MAX_UPLOAD_MB = 100

MM_TO_PT = 72.0 / 25.4

# Standard paper dimensions in PDF points (1 pt = 1/72 inch)
PAPER_SIZES_PT: dict[str, tuple[float, float]] = {
    "A4": (595.0, 842.0),
    "Legal": (612.0, 1008.0),
    "Letter": (612.0, 792.0),
    "4x6": (288.0, 432.0),
}

PAPER_SIZE_ALIASES: dict[str, str] = {
    "a4": "A4",
    "legal": "Legal",
    "letter": "Letter",
    "4x6": "4x6",
    "4×6": "4x6",
    "4x6 photo": "4x6",
    "4×6 photo": "4x6",
    "match original": "Match Original",
    "original": "Match Original",
}

MARGIN_PRESETS_MM: dict[str, float] = {
    "none": 0.0,
    "narrow": 6.35,
    "normal": 12.7,
}

# Supported file extensions grouped by conversion layer
PDF_EXTENSIONS = frozenset({".pdf"})
IMAGE_EXTENSIONS = frozenset({
    ".jpg", ".jpeg", ".png", ".bmp", ".webp", ".gif", ".tif", ".tiff"
})
OFFICE_WORD_EXTENSIONS = frozenset({".doc", ".docx", ".rtf"})
OFFICE_EXCEL_EXTENSIONS = frozenset({".xls", ".xlsx", ".csv"})
OFFICE_PPT_EXTENSIONS = frozenset({".ppt", ".pptx"})
OFFICE_EXTENSIONS = (
    OFFICE_WORD_EXTENSIONS | OFFICE_EXCEL_EXTENSIONS | OFFICE_PPT_EXTENSIONS
)
WEB_TEXT_EXTENSIONS = frozenset({".html", ".htm", ".mhtml", ".svg", ".txt"})

SUPPORTED_EXTENSIONS = (
    PDF_EXTENSIONS | IMAGE_EXTENSIONS | OFFICE_EXTENSIONS | WEB_TEXT_EXTENSIONS
)

# Color detection thresholds
COLOR_RENDER_DPI = 72
COLOR_MAX_SIDE_PX = 600
COLOR_DELTA_THRESHOLD = 18
COLOR_PIXEL_RATIO_THRESHOLD = 0.002
COLOR_PIXEL_COUNT_THRESHOLD = 500

# Security & cleanup limits
MAX_AUTH_FAILURES = 5
AUTH_LOCKOUT_SECONDS = 300
MIN_PASSWORD_LENGTH = 6
ORPHAN_REAPER_AGE_SECONDS = 600
ORPHAN_REAPER_INTERVAL_SECONDS = 60
POST_PRINT_CLEANUP_DELAY_SECONDS = 3.0
COM_CONVERSION_TIMEOUT_SECONDS = 45
EDGE_CONVERSION_TIMEOUT_SECONDS = 30
PRINT_COMMAND_TIMEOUT_SECONDS = 60

REDACTED_FILENAME = "[REDACTED]"
CSV_LOG_COLUMNS = (
    "timestamp",
    "client_name",
    "client_ip",
    "file_ext",
    "paper_size",
    "effective_color_mode",
    "color_decision_source",
    "page_count",
    "copies",
    "total_sheets",
    "status",
    "filename",
)

