import os
import sys
import tempfile
from pathlib import Path

_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", f"sqlite:///{_tmp}/test.db")
os.environ["MEDIA_DIR"] = f"{_tmp}/media"
os.environ["SESSION_SECRET"] = "t" * 40
os.environ["OWNER_DISCORD_ID"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
