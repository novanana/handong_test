import os
from pathlib import Path

DATA_DIR = Path(os.environ.get("REPORT_DATA_DIR", Path(__file__).resolve().parent.parent / "storage"))
UPLOAD_DIR = DATA_DIR / "uploads"
PARSED_DIR = DATA_DIR / "parsed"
DB_PATH = DATA_DIR / "app.db"
MAX_FILE_BYTES = 50 * 1024 * 1024
MAX_FILES_PER_BATCH = 30
# The AI chat (stage 3) calls the paid Claude API, so it stays off unless explicitly switched on.
CHAT_ENABLED = os.environ.get("REPORT_ENABLE_CHAT") == "1"
CORS_ORIGINS =os.environ.get("REPORT_CORS_ORIGINS", "http://localhost:3000").split(",")
