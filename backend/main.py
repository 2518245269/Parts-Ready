import hashlib
import base64
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID, uuid4
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field
from .matching import search_components

DATABASE = Path(os.environ.get("INVENTORY_DB", "data/inventory.sqlite3"))
DATABASE.parent.mkdir(parents=True, exist_ok=True)


@contextmanager
def db(write=False):
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        with conn:
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield conn
    finally:
        conn.close()


with db() as conn:
    conn.executescript(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))
    conn.execute("BEGIN IMMEDIATE")
    for table, additions in {
        "warehouses": {"default_threshold": "INTEGER NOT NULL DEFAULT 0"},
        "intake_drafts": {"title": "TEXT NOT NULL DEFAULT ''"},
        "components": {
            "aliases": "TEXT NOT NULL DEFAULT ''", "catalog_url": "TEXT NOT NULL DEFAULT ''",
            "datasheet_url": "TEXT NOT NULL DEFAULT ''", "archived": "INTEGER NOT NULL DEFAULT 0",
            "unlimited": "INTEGER NOT NULL DEFAULT 0", "threshold": "INTEGER",
            "alerts": "INTEGER NOT NULL DEFAULT 1",
        },
        "stock_movements": {
            "operation": "TEXT NOT NULL DEFAULT ''", "counted": "INTEGER NOT NULL DEFAULT 1",
            "expected": "INTEGER",
        },
    }.items():
        columns = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        for column, definition in additions.items():
            if column not in columns:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
    if conn.execute("PRAGMA user_version").fetchone()[0] < 1:
        conn.execute("PRAGMA user_version = 1")
    identity = conn.execute("SELECT signing_key FROM service_identity WHERE id=1").fetchone()
    if identity:
        signing_key = Ed25519PrivateKey.from_private_bytes(identity[0])
    else:
        signing_key = Ed25519PrivateKey.generate()
        conn.execute("INSERT INTO service_identity VALUES (1, ?)", (signing_key.private_bytes_raw(),))
    for table in ('warehouses', 'members', 'warehouse_managers', 'warehouse_blacklist', 'invites',
                  'components', 'locations', 'stock_balances', 'stock_movements', 'intake_drafts',
                  'intake_receipts', 'bom_sources', 'bom_batches', 'bom_component_refs',
                  'bom_mapping_templates', 'bom_catalog_cache'):
        column = 'id' if table == 'warehouses' else 'warehouse'
        for action in ('INSERT', 'UPDATE', 'DELETE'):
            row = 'OLD' if action == 'DELETE' else 'NEW'
            conn.execute(f"CREATE TRIGGER IF NOT EXISTS change_{table}_{action} AFTER {action} ON {table} "
                         f"BEGIN INSERT INTO warehouse_changes(warehouse,changed_at,entity,action) "
                         f"VALUES ({row}.{column},CAST((julianday('now')-2440587.5)*86400000 AS INTEGER), "
                         f"'{table}','{action}'); END")

app = FastAPI(title="元件库存与选型助手")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://inventory.localhost", "https://localhost", "capacitor://localhost",
                   "http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["GET", "POST", "DELETE", "PATCH"],
    allow_headers=["Authorization", "Content-Type"],
)
bearer = HTTPBearer(auto_error=False)
Role = Literal["editor", "reader"]


@app.get('/api/service-identity')
def service_identity(request: Request, nonce: UUID):
    # Sign only the configured external address or a loopback address of this instance.
    origin = os.environ.get('INVENTORY_PUBLIC_ORIGIN', '').rstrip('/')
    if request.url.hostname in ('localhost', '127.0.0.1', '::1') and not origin:
        origin = str(request.base_url).rstrip('/')
    message = f'parts-ready/service/1\n{origin}\n{nonce}'.encode()
    return {'key': base64.b64encode(signing_key.public_key().public_bytes_raw()).decode(),
            'origin': origin, 'signature': base64.b64encode(signing_key.sign(message)).decode()}


@app.exception_handler(RequestValidationError)
async def invalid_request(_request, _error):
    return JSONResponse(status_code=422, content={"detail": "请检查输入的格式、长度或取值"})


class Login(BaseModel):
    username: str = Field(pattern=r"^[A-Za-z0-9_.-]{3,40}$")
    password: str = Field(min_length=12, max_length=128)


class WarehouseName(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class InviteSpec(BaseModel):
    role: Role
    hours: int = Field(default=24, ge=1, le=168)


class InviteCode(BaseModel):
    code: str = Field(pattern=r"^(?:[0-9]{6}|[A-Za-z0-9_-]{20,64})$")


class RoleChange(BaseModel):
    role: Role
    manager: bool | None = None


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def password_hash(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=64 * 1024**2).hex()


def create_session(conn, account, username):
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    conn.execute("DELETE FROM sessions WHERE expires <= ?", (now,))
    conn.execute("INSERT INTO sessions VALUES (?, ?, ?)", (digest(token), account, now + 86400))
    return {"token": token, "username": username}


def account(conn, credentials):
    row = conn.execute(
        "SELECT account FROM sessions WHERE token = ? AND expires > ?",
        (digest(credentials.credentials), int(time.time())),
    ).fetchone() if credentials else None
    if row is None:
        raise HTTPException(401, "请登录")
    return row["account"]


def membership(conn, warehouse, user, owner=False):
    member = conn.execute(
        "SELECT w.id, w.name, m.role FROM members m JOIN warehouses w ON w.id = m.warehouse "
        "WHERE m.warehouse = ? AND m.account = ?", (warehouse, user)
    ).fetchone()
    if member is None:
        raise HTTPException(404, "仓库不存在或当前账号无权访问")
    if owner and member["role"] != "owner":
        raise HTTPException(403, "此操作需要仓库所有者权限")
    return dict(member)


def manages(conn, warehouse, user):
    return membership(conn, warehouse, user)["role"] == "owner" or bool(conn.execute(
        "SELECT 1 FROM warehouse_managers WHERE warehouse = ? AND account = ?", (warehouse, user)
    ).fetchone())


def require_manager(conn, warehouse, user):
    if not manages(conn, warehouse, user):
        raise HTTPException(403, "此操作需要仓库管理权限")


@app.post("/api/accounts", status_code=201)
def register(form: Login):
    salt = secrets.token_bytes(16)
    stored = f"{salt.hex()}:{password_hash(form.password, salt)}"
    with db(write=True) as conn:
        row = conn.execute(
            "INSERT INTO accounts(username, password_hash) VALUES (?, ?) "
            "ON CONFLICT(username) DO NOTHING RETURNING id", (form.username, stored)
        ).fetchone()
        if row is None:
            raise HTTPException(409, "此服务已有这个用户名。请返回登录，输入原账号密码。")
        return create_session(conn, row["id"], form.username)


@app.post("/api/sessions")
def login(form: Login):
    with db() as conn:
        user = conn.execute("SELECT * FROM accounts WHERE username = ?", (form.username,)).fetchone()
    salt, expected = user["password_hash"].split(":") if user else ("00" * 16, "00" * 64)
    verified = secrets.compare_digest(password_hash(form.password, bytes.fromhex(salt)), expected)
    if not user or not verified:
        raise HTTPException(401, "用户名或密码不正确")
    with db(write=True) as conn:
        return create_session(conn, user["id"], user["username"])


@app.delete("/api/session", status_code=204)
def logout(credentials=Depends(bearer)):
    with db(write=True) as conn:
        if credentials:
            conn.execute("DELETE FROM sessions WHERE token = ?", (digest(credentials.credentials),))
    return Response(status_code=204)


@app.get("/api/warehouses")
def warehouses(credentials=Depends(bearer)):
    with db() as conn:
        user = account(conn, credentials)
        return [dict(row) for row in conn.execute(
            "SELECT w.id, w.name, m.role, "
            "(SELECT MAX(revision) FROM warehouse_changes WHERE warehouse=w.id) AS revision, "
            "(SELECT changed_at FROM warehouse_changes WHERE warehouse=w.id ORDER BY revision DESC LIMIT 1) AS updated_ms "
            "FROM members m JOIN warehouses w ON w.id = m.warehouse "
            "WHERE m.account = ? ORDER BY w.name, w.id", (user,)
        )]


@app.post("/api/warehouses", status_code=201)
def create_warehouse(form: WarehouseName, credentials=Depends(bearer)):
    name = form.name.strip()
    if not name:
        raise HTTPException(422, "请填写仓库名称")
    with db(write=True) as conn:
        user = account(conn, credentials)
        warehouse = conn.execute("INSERT INTO warehouses(name) VALUES (?)", (name,)).lastrowid
        conn.execute("INSERT INTO members VALUES (?, ?, 'owner')", (warehouse, user))
        return membership(conn, warehouse, user)


@app.get("/api/warehouses/{warehouse}")
def warehouse_detail(warehouse: int, credentials=Depends(bearer)):
    with db() as conn:
        user = account(conn, credentials)
        return {**membership(conn, warehouse, user), "manager": manages(conn, warehouse, user)}


@app.get("/api/warehouses/{warehouse}/members")
def members(warehouse: int, credentials=Depends(bearer)):
    with db() as conn:
        require_manager(conn, warehouse, account(conn, credentials))
        return [dict(row) for row in conn.execute(
            "SELECT a.id, a.username, m.role, (m.role = 'owner' OR EXISTS (SELECT 1 FROM warehouse_managers g "
            "WHERE g.warehouse = m.warehouse AND g.account = m.account)) AS manager "
            "FROM members m JOIN accounts a ON a.id = m.account "
            "WHERE m.warehouse = ? ORDER BY a.username", (warehouse,)
        )]


@app.get("/api/warehouses/{warehouse}/invites")
def invites(warehouse: int, credentials=Depends(bearer)):
    with db() as conn:
        membership(conn, warehouse, account(conn, credentials), owner=True)
        return [dict(row) for row in conn.execute(
            "SELECT code, role, expires FROM invites WHERE warehouse = ? AND expires > ? ORDER BY expires DESC",
            (warehouse, int(time.time()))
        )]


@app.post("/api/warehouses/{warehouse}/invites", status_code=201)
def create_invite(warehouse: int, form: InviteSpec, credentials=Depends(bearer)):
    with db(write=True) as conn:
        membership(conn, warehouse, account(conn, credentials), owner=True)
        now = int(time.time())
        expires = now + min(form.hours, 1) * 3600
        conn.execute("DELETE FROM invites WHERE expires <= ?", (now,))
        for _ in range(30):
            code = f"{secrets.randbelow(1_000_000):06d}"
            if conn.execute("INSERT OR IGNORE INTO invites VALUES (?, ?, 'reader', ?)", (code, warehouse, expires)).rowcount:
                return {"code": code, "role": "reader", "expires": expires}
        raise HTTPException(503, "暂时无法生成邀请码，请稍后重试")


@app.delete("/api/warehouses/{warehouse}/invites/{code}", status_code=204)
def revoke_invite(warehouse: int, code: str, credentials=Depends(bearer)):
    with db(write=True) as conn:
        membership(conn, warehouse, account(conn, credentials), owner=True)
        conn.execute("DELETE FROM invites WHERE warehouse = ? AND code = ?", (warehouse, code))
    return Response(status_code=204)


def valid_invite(conn, code):
    invite = conn.execute(
        "SELECT w.id, w.name, i.role, i.expires FROM invites i JOIN warehouses w ON w.id = i.warehouse "
        "WHERE i.code = ? AND i.expires > ?", (code, int(time.time()))
    ).fetchone()
    if invite is None:
        raise HTTPException(404, "邀请码无效、已过期或已撤销")
    return {**dict(invite), "role": "reader"}


def invite_user(request, credentials):
    # Record attempts independently so a rejected code still counts.
    with db(write=True) as conn:
        user = account(conn, credentials)
        now = int(time.time())
        conn.execute("DELETE FROM invite_attempts WHERE attempted <= ?", (now - 600,))
        scopes = (f"account:{user}", f"network:{request.client.host if request.client else 'unknown'}")
        for scope, limit in zip(scopes, (12, 40)):
            if conn.execute("SELECT count(*) FROM invite_attempts WHERE scope = ?", (scope,)).fetchone()[0] >= limit:
                raise HTTPException(429, "邀请码尝试次数过多，请稍后重试")
        conn.executemany("INSERT INTO invite_attempts VALUES (?, ?)", [(scope, now) for scope in scopes])
        return user


@app.post("/api/invites/preview")
def preview_invite(form: InviteCode, request: Request, credentials=Depends(bearer)):
    invite_user(request, credentials)
    with db() as conn:
        return valid_invite(conn, form.code)


@app.post("/api/invites/join")
def join_warehouse(form: InviteCode, request: Request, credentials=Depends(bearer)):
    user = invite_user(request, credentials)
    with db(write=True) as conn:
        invite = valid_invite(conn, form.code)
        if conn.execute("SELECT 1 FROM warehouse_blacklist WHERE warehouse = ? AND account = ?",
                        (invite["id"], user)).fetchone():
            raise HTTPException(403, "该账号无法加入此仓库")
        added = conn.execute("INSERT INTO members VALUES (?, ?, 'reader') ON CONFLICT DO NOTHING", (invite["id"], user))
        if added.rowcount and len(form.code) == 6:
            conn.execute("DELETE FROM invites WHERE code = ?", (form.code,))
        return membership(conn, invite["id"], user)


@app.delete("/api/warehouses/{warehouse}/membership", status_code=204)
def leave(warehouse: int, credentials=Depends(bearer)):
    with db(write=True) as conn:
        user = account(conn, credentials)
        if membership(conn, warehouse, user)["role"] == "owner":
            raise HTTPException(409, "请先转交仓库所有权")
        conn.execute("DELETE FROM members WHERE warehouse = ? AND account = ?", (warehouse, user))
    return Response(status_code=204)


@app.patch("/api/warehouses/{warehouse}/members/{member}")
def change_role(warehouse: int, member: int, form: RoleChange, credentials=Depends(bearer)):
    with db(write=True) as conn:
        actor = account(conn, credentials)
        require_manager(conn, warehouse, actor)
        if membership(conn, warehouse, member)["role"] == "owner":
            raise HTTPException(409, "请通过转交所有权更换所有者")
        if membership(conn, warehouse, actor)["role"] != "owner" and (form.manager is not None or manages(conn, warehouse, member)):
            raise HTTPException(403, "请由仓库所有者设置或调整管理员")
        conn.execute("UPDATE members SET role = ? WHERE warehouse = ? AND account = ?", (form.role, warehouse, member))
        if form.role == "reader" or form.manager is False:
            conn.execute("DELETE FROM warehouse_managers WHERE warehouse = ? AND account = ?", (warehouse, member))
        elif form.manager:
            conn.execute("INSERT OR IGNORE INTO warehouse_managers VALUES (?, ?)", (warehouse, member))
        return {**membership(conn, warehouse, member), "manager": manages(conn, warehouse, member)}


@app.delete("/api/warehouses/{warehouse}/members/{member}", status_code=204)
def remove_member(warehouse: int, member: int, credentials=Depends(bearer)):
    with db(write=True) as conn:
        membership(conn, warehouse, account(conn, credentials), owner=True)
        if membership(conn, warehouse, member)["role"] == "owner":
            raise HTTPException(409, "请先转交仓库所有权")
        conn.execute("DELETE FROM members WHERE warehouse = ? AND account = ?", (warehouse, member))
    return Response(status_code=204)


@app.post("/api/warehouses/{warehouse}/transfer/{member}")
def transfer(warehouse: int, member: int, credentials=Depends(bearer)):
    with db(write=True) as conn:
        user = account(conn, credentials)
        current = membership(conn, warehouse, user, owner=True)
        if user == member:
            return current
        membership(conn, warehouse, member)
        conn.execute("UPDATE members SET role = 'editor' WHERE warehouse = ? AND account = ?", (warehouse, user))
        conn.execute("UPDATE members SET role = 'owner' WHERE warehouse = ? AND account = ?", (warehouse, member))
        return membership(conn, warehouse, user)


@app.get("/api/warehouses/{warehouse}/blacklist")
def blacklist(warehouse: int, credentials=Depends(bearer)):
    with db() as conn:
        membership(conn, warehouse, account(conn, credentials), owner=True)
        return [dict(row) for row in conn.execute(
            "SELECT a.id, a.username FROM warehouse_blacklist b JOIN accounts a ON a.id = b.account "
            "WHERE b.warehouse = ? ORDER BY a.username", (warehouse,)
        )]


@app.post("/api/warehouses/{warehouse}/blacklist/{member}", status_code=204)
def block_member(warehouse: int, member: int, credentials=Depends(bearer)):
    with db(write=True) as conn:
        owner = account(conn, credentials)
        membership(conn, warehouse, owner, owner=True)
        if member == owner:
            raise HTTPException(409, "不能拉黑仓库所有者")
        if not conn.execute("SELECT 1 FROM accounts WHERE id = ?", (member,)).fetchone():
            raise HTTPException(404, "账号不存在")
        conn.execute("INSERT OR IGNORE INTO warehouse_blacklist VALUES (?, ?)", (warehouse, member))
        conn.execute("DELETE FROM members WHERE warehouse = ? AND account = ?", (warehouse, member))
    return Response(status_code=204)


@app.delete("/api/warehouses/{warehouse}/blacklist/{member}", status_code=204)
def unblock_member(warehouse: int, member: int, credentials=Depends(bearer)):
    with db(write=True) as conn:
        membership(conn, warehouse, account(conn, credentials), owner=True)
        conn.execute("DELETE FROM warehouse_blacklist WHERE warehouse = ? AND account = ?", (warehouse, member))
    return Response(status_code=204)


MAX_STOCK = 2_147_483_647
CATALOG_URL = r"^(?:https://(?:item\.szlcsc\.com/[0-9]+\.html|www\.lcsc\.com/product-detail/C[0-9]+\.html)(?:[?#][^\s]*)?)?$"


class ComponentInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    sku: str = Field(default="", max_length=80)
    name: str = Field(min_length=1, max_length=120)
    kind: Literal["standard", "custom"] = "standard"
    catalog_code: str | None = Field(default=None, pattern=r"^[Cc][0-9]+$", max_length=32)
    manufacturer: str = Field(default="", max_length=120)
    model: str = Field(default="", max_length=160)
    footprint: str = Field(default="", max_length=80)
    specs: str = Field(default="", max_length=300)
    drawing: str = Field(default="", max_length=160)
    supplier: str = Field(default="", max_length=200)
    aliases: str = Field(default="", max_length=300)
    catalog_url: str = Field(default="", max_length=500, pattern=CATALOG_URL)
    datasheet_url: str = Field(default="", max_length=500, pattern=r"^(?:https?://[^\s]+)?$")


class LocationInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=80)


class MovementInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    component: int = Field(gt=0)
    location: int = Field(gt=0)
    operation: Literal["receipt", "issue"]
    quantity: int = Field(strict=True, ge=1, le=MAX_STOCK)
    operation_key: UUID
    reason: str = Field(min_length=1, max_length=200)
    reference: str = Field(default="", max_length=120)


def stock_editor(conn, warehouse, credentials):
    user = account(conn, credentials)
    if membership(conn, warehouse, user)["role"] == "reader":
        raise HTTPException(403, "此操作需要仓库编辑权限")
    return user


@app.get("/api/warehouses/{warehouse}/locations")
def list_locations(warehouse: int, credentials=Depends(bearer)):
    with db() as conn:
        membership(conn, warehouse, account(conn, credentials))
        return [dict(row) for row in conn.execute(
            "SELECT id, name FROM locations WHERE warehouse = ? ORDER BY name, id", (warehouse,)
        )]


@app.post("/api/warehouses/{warehouse}/locations", status_code=201)
def create_location(warehouse: int, form: LocationInput, credentials=Depends(bearer)):
    with db(write=True) as conn:
        stock_editor(conn, warehouse, credentials)
        row = conn.execute(
            "INSERT INTO locations(warehouse, name) VALUES (?, ?) "
            "ON CONFLICT(warehouse, name) DO NOTHING RETURNING id, name", (warehouse, form.name)
        ).fetchone()
        if row is None:
            raise HTTPException(409, "此库位已存在")
        return dict(row)


@app.get("/api/warehouses/{warehouse}/components")
def list_components(
    warehouse: int,
    q: Annotated[str, Query(max_length=120)] = "",
    after: Annotated[int, Query(ge=0)] = 0,
    archived: bool = False,
    credentials=Depends(bearer),
):
    with db() as conn:
        membership(conn, warehouse, account(conn, credentials))
        candidates = search_components(q, warehouse_components(conn, warehouse, archived))
        candidates = [part for part in candidates if not part["match"]["conflicts"]]
        start = next((index + 1 for index, part in enumerate(candidates) if part["id"] == after), 0)
        page = candidates[start:start + 50]
        ids = [part["id"] for part in page]
        if ids:
            slots = ", ".join("?" for _ in ids)
            locations = {part_id: [] for part_id in ids}
            for row in conn.execute(
                f"SELECT b.component, l.name, b.quantity FROM stock_balances b JOIN locations l ON l.id = b.location "
                f"WHERE b.warehouse = ? AND b.component IN ({slots}) ORDER BY l.name, l.id", (warehouse, *ids)
            ):
                locations[row["component"]].append({"name": row["name"], "quantity": row["quantity"]})
            for part in page:
                part["locations"] = locations[part["id"]]
        return {"items": page, "next": page[-1]["id"] if len(candidates) > start + 50 else None}


def warehouse_components(conn, warehouse, archived=False):
    return [dict(row) for row in conn.execute(
        """
        SELECT c.*, COALESCE((SELECT SUM(b.quantity) FROM stock_balances b
            WHERE b.warehouse = c.warehouse AND b.component = c.id), 0) AS quantity
        FROM components c WHERE c.warehouse = ? AND c.archived = ? ORDER BY c.id
        """, (warehouse, archived)
    )]


@app.post("/api/warehouses/{warehouse}/components", status_code=201)
def create_component(warehouse: int, form: ComponentInput, credentials=Depends(bearer)):
    with db(write=True) as conn:
        stock_editor(conn, warehouse, credentials)
        return insert_component(conn, warehouse, form)


def component_fields(form):
    data = form.model_dump()
    data["catalog_code"] = form.catalog_code.upper() if form.catalog_code else None
    return data


def insert_component(conn, warehouse, form):
    data = component_fields(form)
    data["sku"] = form.sku or f"PART-{uuid4().hex[:12].upper()}"
    row = conn.execute(
        """
        INSERT INTO components(warehouse, sku, name, kind, catalog_code, manufacturer, model, footprint,
            specs, drawing, supplier, aliases, catalog_url, datasheet_url)
        VALUES (:warehouse, :sku, :name, :kind, :catalog_code, :manufacturer, :model, :footprint,
            :specs, :drawing, :supplier, :aliases, :catalog_url, :datasheet_url)
        ON CONFLICT DO NOTHING RETURNING *
        """, {**data, "warehouse": warehouse}
    ).fetchone()
    if row is None:
        raise HTTPException(409, "仓内料号或商城编号已存在，请回选原档或检查已归档元件")
    return {**dict(row), "quantity": 0}


@app.get("/api/warehouses/{warehouse}/components/{component}/balances")
def component_balances(warehouse: int, component: int, credentials=Depends(bearer)):
    with db() as conn:
        membership(conn, warehouse, account(conn, credentials))
        if not conn.execute("SELECT id FROM components WHERE warehouse = ? AND id = ?", (warehouse, component)).fetchone():
            raise HTTPException(404, "当前仓库中没有此元件")
        return [dict(row) for row in conn.execute(
            "SELECT l.id, l.name, b.quantity FROM stock_balances b JOIN locations l ON l.id = b.location "
            "WHERE b.warehouse = ? AND b.component = ? ORDER BY l.name, l.id", (warehouse, component)
        )]


@app.get("/api/warehouses/{warehouse}/stock-movements")
def list_movements(warehouse: int, before: Annotated[int | None, Query(gt=0)] = None,
                   component: Annotated[int | None, Query(gt=0)] = None, credentials=Depends(bearer)):
    with db() as conn:
        membership(conn, warehouse, account(conn, credentials))
        rows = conn.execute(
            """
            SELECT m.id, m.component, m.location, m.delta, m.balance, m.reason, m.reference, m.occurred_at,
                   m.operation, m.counted,
                   a.username, c.sku, c.name AS component_name, l.name AS location_name
            FROM stock_movements m JOIN accounts a ON a.id = m.actor
                JOIN components c ON c.id = m.component JOIN locations l ON l.id = m.location
            WHERE m.warehouse = ? AND (? IS NULL OR m.id < ?) AND (? IS NULL OR m.component = ?)
            ORDER BY m.id DESC LIMIT 51
            """, (warehouse, before, before, component, component)
        ).fetchall()
        return {"items": [dict(row) for row in rows[:50]], "next": rows[49]["id"] if len(rows) > 50 else None}


@app.post("/api/warehouses/{warehouse}/stock-movements", status_code=201)
def post_movement(warehouse: int, form: MovementInput, credentials=Depends(bearer)):
    with db(write=True) as conn:
        user = stock_editor(conn, warehouse, credentials)
        key = (warehouse, form.component, form.location)
        delta = form.quantity if form.operation == "receipt" else -form.quantity
        stamp = str(form.operation_key)
        existing = conn.execute(
            "SELECT id, component, location, delta, reason, reference, balance FROM stock_movements "
            "WHERE warehouse = ? AND actor = ? AND operation_key = ?", (warehouse, user, stamp)
        ).fetchone()
        if existing:
            if tuple(existing)[1:6] != (form.component, form.location, delta, form.reason, form.reference):
                raise HTTPException(409, "此操作编号已用于其他库存变更")
            return {"id": existing["id"], "balance": existing["balance"]}
        component = conn.execute("SELECT unlimited, archived FROM components WHERE warehouse = ? AND id = ?", key[:2]).fetchone()
        location = conn.execute("SELECT id FROM locations WHERE warehouse = ? AND id = ?", (warehouse, form.location)).fetchone()
        if component is None or location is None:
            raise HTTPException(404, "元件或库位不属于当前仓库")
        if component["archived"]:
            raise HTTPException(409, "请先恢复已归档的元件")
        return write_stock(conn, key, user, stamp, delta, form.reason, form.reference,
                           form.operation, not component["unlimited"])


def stock_quantity(conn, key):
    current = conn.execute(
        "SELECT quantity FROM stock_balances WHERE warehouse = ? AND component = ? AND location = ?", key
    ).fetchone()
    return current["quantity"] if current else 0


def write_stock(conn, key, user, stamp, delta, reason, reference, operation, counted=True, expected=None):
    current = stock_quantity(conn, key)
    balance = current + delta if counted else current
    if not 0 <= balance <= MAX_STOCK:
        detail = "此库位库存不足，请刷新后核对数量" if balance < 0 else "变更后的库位余额超过系统上限"
        raise HTTPException(409, detail)
    conn.execute(
        "INSERT INTO stock_balances VALUES (?, ?, ?, ?) "
        "ON CONFLICT(warehouse, component, location) DO UPDATE SET quantity = excluded.quantity", (*key, balance)
    )
    row = conn.execute(
        "INSERT INTO stock_movements(warehouse, component, location, actor, operation_key, delta, balance, "
        "reason, reference, occurred_at, operation, counted, expected) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id",
        (*key, user, stamp, delta, balance, reason, reference, int(time.time()), operation, counted, expected)
    ).fetchone()
    return {"id": row["id"], "balance": balance}


from . import bom, intake, inventory_management  # noqa: E402
