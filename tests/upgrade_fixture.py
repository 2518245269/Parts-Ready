"""Seed the same username in two independent pre-migration databases."""

import hashlib
import sqlite3
import sys
import time
from pathlib import Path


def seed(path, warehouse, quantity):
    schema = Path(__file__).resolve().parents[1] / "backend" / "schema.sql"
    salt = bytes(range(16))
    password = hashlib.scrypt(b"UpgradeFixture-Password", salt=salt, n=2**15, r=8, p=1, maxmem=64 * 1024**2)
    with path.open("xb"):
        pass
    with sqlite3.connect(path) as database:
        database.executescript(schema.read_text(encoding="utf-8"))
        database.execute("INSERT INTO accounts VALUES (1, 'upgrade_fixture', ?)", (f"{salt.hex()}:{password.hex()}",))
        database.execute("INSERT INTO warehouses VALUES (1, ?)", (warehouse,))
        database.execute("INSERT INTO members VALUES (1, 1, 'owner')")
        database.execute("INSERT INTO components VALUES (1, 1, 'RETAIN-1', '旧版试件', 'standard', NULL, '', '', '', '', '', '')")
        database.execute("INSERT INTO locations VALUES (1, 1, 'A3')")
        database.execute("INSERT INTO stock_balances VALUES (1, 1, 1, ?)", (quantity,))
        database.execute("INSERT INTO stock_movements VALUES (1, 1, 1, 1, 1, 'fixture', ?, ?, '原始流水', '', ?)",
                         (quantity, quantity, int(time.time())))


if __name__ == "__main__":
    directory = Path(sys.argv[1])
    seed(directory / "legacy.sqlite3", "升级验收旧仓", 24)
    seed(directory / "current.sqlite3", "升级验收新仓", 5)
