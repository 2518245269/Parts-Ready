"""Run the packaged per-user warehouse service on loopback."""

import logging
import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import uvicorn


def main():
    base = Path(os.environ.get("INVENTORY_LOCAL_STATE") or (Path(os.environ["LOCALAPPDATA"]) / "ComponentInventory"))
    base.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("INVENTORY_DB", str(base / "data" / "inventory.sqlite3"))
    logging.basicConfig(filename=base / "local-service.log", level=logging.WARNING, encoding="utf-8")
    try:
        source = Path(os.environ["INVENTORY_DB"])
        if len(sys.argv) == 3 and sys.argv[1] in ("--update-backup", "--update-restore"):
            snapshot = Path(sys.argv[2])
            if sys.argv[1] == "--update-backup":
                from backend.backup import backup

                backup(source, snapshot)
            else:
                with closing(sqlite3.connect(snapshot.resolve(strict=True).as_uri() + "?mode=ro", uri=True)) as saved:
                    with closing(sqlite3.connect(source)) as live:
                        saved.backup(live)
            return
        legacy_recovery = os.environ.get("INVENTORY_LEGACY_BACKUP") == "1"
        if legacy_recovery or source.is_file():
            from backend.backup import backup
            from uuid import uuid4

            # Recovery must never create an empty database in place of missing legacy data.
            with closing(sqlite3.connect(source.resolve(strict=True).as_uri() + "?mode=ro", uri=True)) as legacy:
                version = legacy.execute("PRAGMA user_version").fetchone()[0]
            if version < 1:
                label = "legacy" if legacy_recovery else "current"
                backup(source, base / "backups" / f"{label}-{uuid4().hex}.sqlite3")
        from backend.main import app

        uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("INVENTORY_LOCAL_PORT", "8766")),
                    access_log=False, log_config=None, use_colors=False)
    except Exception:
        logging.exception("本机仓库服务启动失败")
        raise


if __name__ == "__main__":
    main()
