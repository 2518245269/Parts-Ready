"""Saved arrival drafts, read-only previews and atomic posting."""

import json
import time
from collections import defaultdict
from hashlib import sha256
from typing import Literal
from uuid import UUID, uuid4

from fastapi import Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from .main import (
    CATALOG_URL, MAX_STOCK, ComponentInput, account, app, bearer, db, insert_component, membership,
    stock_editor, stock_quantity, warehouse_components, write_stock,
)
from .matching import identity, search_components

PATH = "/api/warehouses/{warehouse}/intake-drafts"


class ProductInfo(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(default="", max_length=120)
    model: str = Field(default="", max_length=160)
    manufacturer: str = Field(default="", max_length=120)
    footprint: str = Field(default="", max_length=80)
    raw: str = Field(default="", max_length=2000)


class IntakeRow(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    line: int = Field(gt=0, le=100_000)
    description: str = Field(default="", max_length=300)
    raw_quantity: str = Field(default="", max_length=80)
    quantity: int | None = Field(default=None, strict=True, ge=1, le=MAX_STOCK)
    location: int | None = Field(default=None, gt=0)
    location_text: str = Field(default="", max_length=80)
    catalog_code: str = Field(default="", pattern=r"^(?:[Cc][0-9]+)?$", max_length=32)
    catalog_url: str = Field(default="", max_length=500, pattern=CATALOG_URL)
    product: ProductInfo | None = None
    market_entry: UUID | None = None
    component: int | None = Field(default=None, gt=0)
    new_part: ComponentInput | None = None
    deferred: bool = False


class IntakeSave(BaseModel):
    version: int = Field(default=0, ge=0)
    rows: list[IntakeRow] = Field(max_length=250)
    preview: bool = True


class MarketStatus(BaseModel):
    entries: list[UUID] = Field(max_length=250)


class IntakeCommand(BaseModel):
    version: int = Field(gt=0)


class DraftName(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=100)


class RenameDraft(DraftName, IntakeCommand):
    pass


class IntakeConfirm(IntakeCommand):
    operation_key: UUID
    snapshot: str = Field(pattern=r"^[a-f0-9]{64}$")


def json_text(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def get_draft(conn, warehouse, draft):
    row = conn.execute(
        "SELECT * FROM intake_drafts WHERE warehouse = ? AND id = ?", (warehouse, str(draft))
    ).fetchone()
    if row is None:
        raise HTTPException(404, "当前仓库中没有此到货草稿")
    return dict(row)


def draft_details(draft):
    return {**draft, "rows": json.loads(draft["rows"]), "completed": json.loads(draft["completed"])}


def check_version(draft, version):
    if draft["state"] != "open" or draft["version"] != version:
        raise HTTPException(409, "草稿已变更，请重新打开并核对")


def identifiers(part):
    keys = {(key, identity(part.get(key))) for key in ("sku", "catalog_code") if part.get(key)}
    if part.get("manufacturer") and part.get("model"):
        keys.add(("model", (identity(part["manufacturer"]), identity(part["model"]))))
    return keys


def public_part(part):
    return {key: part[key] for key in (
        "id", "sku", "name", "model", "manufacturer", "catalog_code", "footprint", "specs",
        "drawing", "quantity", "unlimited",
    ) if key in part}


def stock_locations(conn, warehouse, locations):
    stock = defaultdict(list)
    for entry in conn.execute(
        "SELECT component, location, quantity FROM stock_balances WHERE warehouse = ?", (warehouse,)
    ):
        stock[entry["component"]].append({
            "id": entry["location"], "name": locations.get(entry["location"]), "quantity": entry["quantity"],
        })
    return stock


def candidate_details(parts, stock):
    return [{**public_part(part), "match": part["match"], "locations": stock[part["id"]]} for part in parts[:50]]


def product_candidates(description, parts, code="", product=None):
    if product:
        source = {key: product.get(key, "") for key in ("model", "manufacturer", "footprint")}
        source["catalog_code"] = code
        identifiers = {key: identity(source[key]) for key in ("catalog_code", "model") if source[key]}
        plausible = [part for part in parts if any(identity(part.get(key)) == value for key, value in identifiers.items())]
        return search_components("", plausible, source)
    return search_components(description, parts, {"catalog_code": code} if code else None) if description or code else []


def make_preview(conn, warehouse, draft, locations):
    parts = warehouse_components(conn, warehouse)
    parts_by_id = {part["id"]: part for part in parts}
    locations_by_name = {identity(name): key for key, name in locations.items()}
    stock = stock_locations(conn, warehouse, locations)
    all_keys = defaultdict(list)
    for part in parts + warehouse_components(conn, warehouse, True):
        for key in identifiers(part):
            all_keys[key].append(part)

    groups, planned_keys, lines = {}, {}, []
    completed = json.loads(draft["completed"])
    source_rows = json.loads(draft["rows"])
    claimed = claimed_market_entries(conn, warehouse, [row["market_entry"] for row in source_rows if row.get("market_entry")])
    for row in source_rows:
        number = str(row["line"])
        if number in completed:
            lines.append({"line": row["line"], "status": "posted", **completed[number]})
            continue
        product = row.get("product")
        candidates = product_candidates(row["description"], parts, row["catalog_code"], product)
        exact = [part for part in candidates if part["match"]["exact"]]
        compatible = [part for part in candidates if not part["match"]["conflicts"]]
        chosen = parts_by_id.get(row["component"])
        if not row["component"] and not row["new_part"] and len(exact) == 1:
            chosen = exact[0]
        selected_code = identity(chosen.get("catalog_code")) if chosen else ""
        chosen_match = chosen and next((part["match"] for part in candidates if part["id"] == chosen["id"]), None)
        if (selected_code and row["catalog_code"] and selected_code != identity(row["catalog_code"])) or (
            product and chosen and (not chosen_match or chosen_match["conflicts"])
        ):
            chosen = None
        matched = {
            **row, "selected": chosen["id"] if chosen else None,
            "candidates": candidate_details(candidates, stock),
            "candidate_count": len(candidates),
            "status": "matched" if chosen else "choose" if compatible or (product and candidates) or row["component"] else "suspected",
        }
        lines.append(matched)
        if row.get("market_entry") in claimed:
            matched.update(status="deferred", message="这项立创选料已经入库，请移除本行")
            continue
        if row["catalog_url"].startswith("https://www.lcsc.com/product-detail/") and row["catalog_code"]:
            url_code = row["catalog_url"].split("/product-detail/", 1)[1].split(".html", 1)[0]
            if identity(url_code) != identity(row["catalog_code"]):
                matched.update(status="choose", message="商品链接与编号不一致，请核对")
                continue
        if row["deferred"]:
            matched.update(status="deferred", message="已暂缓")
            continue
        if row["component"] and not chosen:
            matched["message"] = "所选档案不可用或与商品资料有冲突，请核对后重新选料"
            continue

        new_part = row["new_part"]
        if new_part:
            pasted_code = identity(row["catalog_code"])
            if pasted_code and new_part["catalog_code"] and pasted_code != identity(new_part["catalog_code"]):
                matched.update(status="suspected", message="两处 C 编号不同，请核对")
                continue
            new_part["catalog_code"] = (new_part["catalog_code"] or row["catalog_code"] or "").upper() or None
            new_part["catalog_url"] = new_part["catalog_url"] or row["catalog_url"]
            keys = identifiers(new_part)
            duplicates = {part["id"]: part for key in keys for part in all_keys[key]}
            if duplicates:
                matched.update(
                    status="choose", message="拟建档案的标识已有记录，请回选原档或恢复归档",
                    existing=[{**public_part(part), "archived": part["archived"]} for part in duplicates.values()],
                )
                continue
            related = {planned_keys[key] for key in keys if key in planned_keys}
            group_key = next(iter(related)) if len(related) == 1 else f"new:{number}"
            if len(related) > 1 or (related and groups[group_key]["new_part"] != new_part):
                matched.update(status="suspected", message="同一标识的拟建资料不一致，请统一后重新预览")
                continue
            part = new_part
            matched["status"] = "new"
        elif chosen:
            group_key = f"part:{chosen['id']}"
            part = chosen
        else:
            continue

        location = row["location"] or locations_by_name.get(identity(row["location_text"]))
        if location not in locations:
            matched["message"] = "请选择仓内库位"
            continue
        if not row["quantity"]:
            matched["message"] = "请填写实收件数，整包需先换算为件"
            continue
        group = groups.setdefault(group_key, {
            "key": group_key, "part": public_part(part), "new_part": new_part, "total": 0, "allocations": {},
        })
        if new_part:
            for key in keys:
                planned_keys[key] = group_key
        before = stock_quantity(conn, (warehouse, chosen["id"], location)) if chosen else 0
        unlimited = bool(part.get("unlimited"))
        allocation = group["allocations"].setdefault(location, {
            "location": location, "name": locations[location], "before": None if unlimited else before,
            "after": None if unlimited else before, "quantity": 0, "lines": [],
        })
        if not unlimited and before + allocation["quantity"] + row["quantity"] > MAX_STOCK:
            matched["message"] = "入库后余额超过系统上限"
            if not allocation["lines"]:
                del group["allocations"][location]
            if not group["allocations"]:
                del groups[group_key]
            continue
        group["total"] += row["quantity"]
        allocation["quantity"] += row["quantity"]
        if not unlimited:
            allocation["after"] = before + allocation["quantity"]
        allocation["lines"].append({"line": row["line"], "quantity": row["quantity"], "description": row["description"]})
        matched["status"] = "ready_new" if new_part else "ready"
    result = list(groups.values())
    for group in result:
        group["allocations"] = list(group["allocations"].values())
    return {
        "groups": result, "lines": lines, "total": sum(group["total"] for group in result),
        "snapshot": sha256(json_text({"groups": result, "version": draft["version"]}).encode()).hexdigest(),
    }


def warehouse_locations(conn, warehouse):
    return {row["id"]: row["name"] for row in conn.execute(
        "SELECT id, name FROM locations WHERE warehouse = ?", (warehouse,)
    )}


@app.get("/api/warehouses/{warehouse}/intake-candidates")
def live_candidates(warehouse: int, q: str = Query(default="", max_length=300),
                    code: str = Query(default="", pattern=r"^(?:[Cc][0-9]+)?$", max_length=32),
                    model: str = Query(default="", max_length=160),
                    manufacturer: str = Query(default="", max_length=120),
                    footprint: str = Query(default="", max_length=80),
                    credentials=Depends(bearer)):
    with db() as conn:
        membership(conn, warehouse, account(conn, credentials))
        if not q.strip() and not code and not model:
            return {"items": [], "count": 0}
        product = {"model": model, "manufacturer": manufacturer, "footprint": footprint} if any((model, manufacturer, footprint)) else None
        parts = product_candidates(q, warehouse_components(conn, warehouse), code, product)
        return {"items": candidate_details(parts, stock_locations(conn, warehouse, warehouse_locations(conn, warehouse))),
                "count": len(parts)}


@app.get(PATH)
def list_drafts(warehouse: int, offset: int = Query(default=0, ge=0), credentials=Depends(bearer)):
    with db() as conn:
        membership(conn, warehouse, account(conn, credentials))
        return [dict(row) for row in conn.execute(
            "SELECT id, updated, state, version, json_array_length(rows) AS row_count, "
            "(SELECT count(*) FROM json_each(completed)) AS posted_count, "
            "COALESCE(NULLIF(title, ''), (SELECT json_extract(value, '$.description') FROM json_each(rows) "
            "WHERE trim(COALESCE(json_extract(value, '$.description'), '')) != '' LIMIT 1)) AS title "
            "FROM intake_drafts WHERE warehouse = ? AND state != 'cancelled' "
            "ORDER BY state = 'open' DESC, updated DESC, rowid DESC LIMIT 50 OFFSET ?", (warehouse, offset)
        )]


@app.post(PATH, status_code=201)
def create_named_draft(warehouse: int, form: DraftName, credentials=Depends(bearer)):
    with db(write=True) as conn:
        actor = stock_editor(conn, warehouse, credentials)
        draft = str(uuid4())
        conn.execute("INSERT INTO intake_drafts(id, warehouse, actor, updated, rows, title) VALUES (?, ?, ?, ?, '[]', ?)",
                     (draft, warehouse, actor, int(time.time()), form.title))
        return draft_details(get_draft(conn, warehouse, draft))


@app.patch(PATH + "/{draft}")
def rename_draft(warehouse: int, draft: UUID, form: RenameDraft, credentials=Depends(bearer)):
    with db(write=True) as conn:
        stock_editor(conn, warehouse, credentials)
        saved = get_draft(conn, warehouse, draft)
        check_version(saved, form.version)
        if saved["title"] != form.title:
            conn.execute("UPDATE intake_drafts SET title = ?, updated = ?, version = version + 1 WHERE id = ?",
                         (form.title, int(time.time()), str(draft)))
        return draft_details(get_draft(conn, warehouse, draft))


def claimed_market_entries(conn, warehouse, entries):
    if not entries:
        return set()
    placeholders = ", ".join("?" for _ in entries)
    return {row["entry"] for row in conn.execute(
        f"SELECT entry FROM intake_market_claims WHERE warehouse = ? AND entry IN ({placeholders})",
        (warehouse, *entries),
    )}


@app.post(PATH + "/market-status")
def market_status(warehouse: int, form: MarketStatus, credentials=Depends(bearer)):
    with db() as conn:
        membership(conn, warehouse, account(conn, credentials))
        return sorted(claimed_market_entries(conn, warehouse, [str(entry) for entry in set(form.entries)]))


@app.get(PATH + "/{draft}")
def open_draft(warehouse: int, draft: UUID, credentials=Depends(bearer)):
    with db() as conn:
        membership(conn, warehouse, account(conn, credentials))
        return draft_details(get_draft(conn, warehouse, draft))


@app.get(PATH + "/{draft}/receipts/{receipt}")
def open_receipt(warehouse: int, draft: UUID, receipt: int, credentials=Depends(bearer)):
    with db() as conn:
        membership(conn, warehouse, account(conn, credentials))
        result = conn.execute(
            "SELECT r.result, a.username FROM intake_receipts r JOIN accounts a ON a.id = r.actor "
            "WHERE r.warehouse = ? AND r.draft = ? AND r.id = ?", (warehouse, str(draft), receipt)
        ).fetchone()
        if result is None:
            raise HTTPException(404, "当前草稿中没有此入库回执")
        record = json.loads(result["result"])
        return {"receipt": record["receipt"], "total": record["total"], "allocations": record["allocations"],
                "username": result["username"]}


@app.post(PATH + "/{draft}")
def save_draft(warehouse: int, draft: UUID, form: IntakeSave, credentials=Depends(bearer)):
    with db(write=True) as conn:
        actor = stock_editor(conn, warehouse, credentials)
        requested = {row.line: row.model_dump(mode="json") for row in form.rows}
        if len(requested) != len(form.rows) or any(row.component and row.new_part for row in form.rows):
            raise HTTPException(422, "原行号重复，或同时选择了原档和拟建档")
        market_entries = [row.market_entry for row in form.rows if row.market_entry]
        if len(market_entries) != len(set(market_entries)):
            raise HTTPException(422, "同一条立创选料只能在草稿里出现一次")
        stamp = int(time.time())
        if form.version == 0:
            created = conn.execute(
                "INSERT INTO intake_drafts(id, warehouse, actor, updated, rows) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT DO NOTHING", (str(draft), warehouse, actor, stamp, json_text(list(requested.values())))
            )
            saved = get_draft(conn, warehouse, draft)
            if not created.rowcount and (saved["version"] != 1 or json.loads(saved["rows"]) != list(requested.values())):
                raise HTTPException(409, "草稿已存在，请重新打开并核对")
        else:
            saved = get_draft(conn, warehouse, draft)
            completed = json.loads(saved["completed"])
            for original in json.loads(saved["rows"]):
                if str(original["line"]) in completed:
                    requested[original["line"]] = original
            rows = sorted(requested.values(), key=lambda row: row["line"])
            if saved["state"] != "open" or (
                saved["version"] != form.version
                and not (saved["version"] == form.version + 1 and rows == json.loads(saved["rows"]))
            ):
                raise HTTPException(409, "草稿已变更，请重新打开并核对")
            if rows != json.loads(saved["rows"]):
                conn.execute("UPDATE intake_drafts SET version = version + 1, updated = ?, rows = ? WHERE id = ?",
                             (stamp, json_text(rows), str(draft)))
        saved = get_draft(conn, warehouse, draft)
        preview = make_preview(conn, warehouse, saved, warehouse_locations(conn, warehouse)) if form.preview else None
        return {"draft": draft_details(saved), "preview": preview}


@app.post(PATH + "/{draft}/cancel")
def cancel_draft(warehouse: int, draft: UUID, form: IntakeCommand, credentials=Depends(bearer)):
    with db(write=True) as conn:
        stock_editor(conn, warehouse, credentials)
        saved = get_draft(conn, warehouse, draft)
        if saved["state"] != "cancelled":
            check_version(saved, form.version)
            state = "closed" if json.loads(saved["completed"]) else "cancelled"
            conn.execute("UPDATE intake_drafts SET state = ?, version = version + 1 WHERE id = ?", (state, str(draft)))
        return draft_details(get_draft(conn, warehouse, draft))


@app.post(PATH + "/{draft}/confirm")
def confirm_draft(warehouse: int, draft: UUID, form: IntakeConfirm, credentials=Depends(bearer)):
    with db(write=True) as conn:
        actor = stock_editor(conn, warehouse, credentials)
        saved = get_draft(conn, warehouse, draft)
        payload = json_text(form.model_dump(mode="json"))
        existing = conn.execute(
            "SELECT request, result FROM intake_receipts WHERE draft = ? AND operation_key = ?",
            (str(draft), str(form.operation_key)),
        ).fetchone()
        if existing:
            if existing["request"] != payload:
                raise HTTPException(409, "此操作编号已用于另一份确认")
            return json.loads(existing["result"])
        check_version(saved, form.version)
        preview = make_preview(conn, warehouse, saved, warehouse_locations(conn, warehouse))
        if preview["snapshot"] != form.snapshot:
            raise HTTPException(409, "档案、库位或库存已变化，请重新预览后确认")
        if not preview["groups"]:
            raise HTTPException(422, "没有可确认的到货行")
        receipt = conn.execute(
            "INSERT INTO intake_receipts(warehouse, draft, actor, operation_key, request, result) "
            "VALUES (?, ?, ?, ?, ?, '') RETURNING id", (warehouse, str(draft), actor, str(form.operation_key), payload)
        ).fetchone()["id"]
        number = f"RK-{receipt:06d}"
        completed = json.loads(saved["completed"])
        market_entries = {row["line"]: row["market_entry"] for row in json.loads(saved["rows"]) if row.get("market_entry")}
        recorded = []
        for group in preview["groups"]:
            part = group["part"]
            if group["new_part"]:
                part = insert_component(conn, warehouse, ComponentInput.model_validate(group["new_part"]))
            for allocation in group["allocations"]:
                movement = write_stock(
                    conn, (warehouse, part["id"], allocation["location"]), actor, str(uuid4()),
                    allocation["quantity"], "到货入库", number, "receipt", not part["unlimited"],
                )
                recorded.append({**allocation, "component": public_part(part), "movement": movement["id"]})
                for source in allocation["lines"]:
                    market_entry = market_entries.get(source["line"])
                    if market_entry:
                        conn.execute("INSERT INTO intake_market_claims VALUES (?, ?, ?)", (warehouse, market_entry, receipt))
                    completed[str(source["line"])] = {
                        "receipt": number, "movement": movement["id"], "component": part["sku"],
                        "name": part["name"], "quantity": source["quantity"], "location_name": allocation["name"],
                    }
        state = "closed" if len(completed) == len(json.loads(saved["rows"])) else "open"
        conn.execute(
            "UPDATE intake_drafts SET version = version + 1, updated = ?, completed = ?, state = ? WHERE id = ?",
            (int(time.time()), json_text(completed), state, str(draft)),
        )
        result = {"receipt": number, "total": preview["total"], "allocations": recorded,
                  "draft": draft_details(get_draft(conn, warehouse, draft))}
        conn.execute("UPDATE intake_receipts SET result = ? WHERE id = ?", (json_text(result), receipt))
        return result
