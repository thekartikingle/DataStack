"""Uvicorn entrypoint for DataStack FastAPI Backend (M10)."""

from __future__ import annotations

import uvicorn

from datastack.api.app import create_app
from datastack.api.config import ApiConfig


def main() -> None:
    cfg = ApiConfig.from_env()
    app = create_app(cfg)
    uvicorn.run(app, host=cfg.host, port=cfg.port, workers=1)


if __name__ == "__main__":
    main()
