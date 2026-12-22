import os
from getpass import getpass

import uvicorn

from backend.storage.database import migrate


if __name__ == "__main__":
    if not os.getenv("FCPT_PASSWORD"):
        os.environ["FCPT_PASSWORD"] = getpass("Local fcpt database password (hidden): ")
    migrate()
    uvicorn.run("backend.main:app", host="127.0.0.1", port=8000)
