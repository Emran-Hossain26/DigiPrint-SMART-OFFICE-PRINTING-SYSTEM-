"""Privacy tests verifying strict [REDACTED] filename logging when OFF."""

from __future__ import annotations

from pathlib import Path

from host.config import HostConfigManager
from host.logger import PrintLogEntry, PrivacyAppLogger, RedactedPrintLogger
from shared.constants import REDACTED_FILENAME


def test_host_config_defaults_log_filenames_off(tmp_path: Path) -> None:
    mgr = HostConfigManager(data_dir=tmp_path / "host_data")
    cfg = mgr.get()
    assert cfg.log_filenames is False


def test_csv_and_app_logs_redact_filenames_when_off(tmp_path: Path) -> None:
    cfg_mgr = HostConfigManager(data_dir=tmp_path / "host_data")
    sensitive_name = "HR_Confidential_Salary_Increment_2026.pdf"

    csv_logger = RedactedPrintLogger(
        cfg_mgr.logs_dir,
        log_filenames_getter=lambda: cfg_mgr.get().log_filenames,
    )
    app_logger = PrivacyAppLogger(
        cfg_mgr.logs_dir,
        log_filenames_getter=lambda: cfg_mgr.get().log_filenames,
    )

    try:
        written = csv_logger.log_print(
            PrintLogEntry(
                client_name="Rina",
                client_ip="192.168.1.22",
                file_ext=".pdf",
                paper_size="A4",
                effective_color_mode="bw",
                color_decision_source="auto-bw",
                page_count=4,
                copies=1,
                total_sheets=4,
                status="Printed",
                original_filename=sensitive_name,
            )
        )
        assert written["filename"] == REDACTED_FILENAME

        app_logger.info("Job completed", filename=sensitive_name)

        csv_text = csv_logger.csv_path.read_text(encoding="utf-8")
        app_text = app_logger.log_path.read_text(encoding="utf-8")

        assert sensitive_name not in csv_text
        assert "Salary_Increment" not in csv_text
        assert REDACTED_FILENAME in csv_text

        assert sensitive_name not in app_text
        assert "Salary_Increment" not in app_text
        assert REDACTED_FILENAME in app_text

        rows = csv_logger.read_recent()
        assert len(rows) == 1
        assert rows[0]["filename"] == REDACTED_FILENAME

        # Even if enabled later, historical row stays [REDACTED]
        cfg_mgr.update(log_filenames=True)
        enabled_row = csv_logger.log_print(
            PrintLogEntry(
                client_name="Hasan",
                client_ip="192.168.1.23",
                file_ext=".docx",
                paper_size="A4",
                effective_color_mode="color",
                color_decision_source="manual-color",
                page_count=2,
                copies=1,
                total_sheets=2,
                status="Printed",
                original_filename="=LeavePolicy.docx",
            )
        )
        assert enabled_row["filename"] == "'=LeavePolicy.docx"
    finally:
        app_logger.close()

