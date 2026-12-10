"""Create and verify a consistent SQLite snapshot while the service is running."""

import argparse
import sqlite3
from contextlib import closing
from pathlib import Path


def backup(source, destination):
    source = source.resolve(strict=True)
    destination = destination.resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("xb"):
        pass
    try:
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as live:
            with closing(sqlite3.connect(destination)) as snapshot:
                live.backup(snapshot)
                check = snapshot.execute("PRAGMA integrity_check").fetchone()[0]
                if check != "ok":
                    raise RuntimeError(check)
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
    return destination


def main():
    parser = argparse.ArgumentParser(description="为仓库 SQLite 数据库创建可校验的备份，不覆盖现有文件")
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    paths = parser.parse_args()
    print(backup(paths.source, paths.destination))


if __name__ == "__main__":
    main()
