import os
import tempfile
from pathlib import Path

import pytest

# keep test uploads out of the real storage folder; must be set before app.config is imported
os.environ["REPORT_DATA_DIR"] = tempfile.mkdtemp(prefix="report-test-")

MUAN_DIR = Path(__file__).resolve().parents[2]
SURVEY_FOLDERS = ["CCTV조사", "맨홀조사", "연막조사"]


def muan_files(include_lock_files: bool = False) -> list[Path]:
    files = []
    for folder in SURVEY_FOLDERS:
        for f in sorted((MUAN_DIR / folder).glob("*.xls*")):
            if include_lock_files or not f.name.startswith("~$"):
                files.append(f)
    return files


requires_muan = pytest.mark.skipif(len(muan_files()) != 9, reason="무안 조사자료 9개 파일이 필요해요")
