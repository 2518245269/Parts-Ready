"""Component maintenance, threshold settings, counts and location transfers."""

import json
import sqlite3
from typing import Literal
from uuid import UUID, uuid4

from fastapi import Depends, HTTPException, Response
from pydantic import BaseModel, Field

from .main import (
    MAX_STOCK, ComponentInput, account, app, bearer, component_fields, db, membership,
    stock_editor, stock_quantity, warehouse_components, write_stock,
)

PATH = "/api/warehouses/{warehouse}"
PART = PATH + "/components/{component}"


class AlertSettings(BaseModel):
    threshold: int | None = Field(default=None, strict=True, ge=0, le=MAX_STOCK)
    alerts: bool = True


class WarehouseSettings(BaseModel):
    default_threshold: int = Field(strict=True, ge=0, le=MAX_STOCK)


class StockAction(BaseModel):
    operation_key: UUID


class Count(StockAction):
    location: int = Field(gt=0)
    quantity: int = Field(strict=True, ge=0, le=MAX_STOCK)
    expected: int = Field(strict=True, ge=0, le=MAX_STOCK)


class Transfer(StockAction):
    source: int = Field(gt=0)
    destination: int = Field(gt=0)
    quantity: int = Field(strict=True, ge=1, le=MAX_STOCK)


class CountAtLocation(BaseModel):
    location: int = Field(gt=0)
    quantity: int = Field(strict=True, ge=0, le=MAX_STOCK)


class ModeChange(StockAction):
    mode: Literal["counted", "unlimited"]
    counts: list[CountAtLocation] = Field(default_factory=list, max_length=1000)


class Archive(BaseModel):
    archived: bool


def read_part(conn, warehouse, component, active=False):
    part = conn.execute("SELECT * FROM components WHERE warehouse = ? AND id = ?", (warehouse, component)).fetchone()
    if part is None:
        raise HTTPException(404, "当前仓库中没有此元件")
    if active and part["archived"]:
        raise HTTPException(409, "请先恢复已归档的元件")
    return dict(part)


def check_locations(conn, warehouse, locations):
    valid = {row["id"] for row in conn.execute("SELECT id FROM locations WHERE warehouse = ?", (warehouse,))}
    if not set(locations) <= valid:
        raise HTTPException(404, "库位不属于当前仓库")


def previous_action(conn, warehouse, actor, component, kind, form):
    request = json.dumps([component, kind, form.model_dump(mode="json")], sort_keys=True)
    key = (warehouse, actor, str(form.operation_key))
    stored = conn.execute(
        "SELECT request, result FROM stock_operations WHERE warehouse = ? AND actor = ? AND operation_key = ?", key,
    ).fetchone()
    if stored and stored["request"] != request:
        raise HTTPException(409, "此操作编号已用于其他操作")
    return ((key, request), json.loads(stored["result"]) if stored else None)


def store_action(conn, action, result):
    key, request = action
    conn.execute("INSERT INTO stock_operations VALUES (?, ?, ?, ?, ?)", (*key, request, json.dumps(result)))
    return result


@app.get(PATH + "/stock-alerts")
def alerts(warehouse: int, credentials=Depends(bearer)):
    with db() as conn:
        membership(conn, warehouse, account(conn, credentials))
        default = conn.execute("SELECT default_threshold FROM warehouses WHERE id = ?", (warehouse,)).fetchone()[0]
        items = []
        for part in warehouse_components(conn, warehouse):
            threshold = default if part["threshold"] is None else part["threshold"]
            if part["alerts"] and not part["unlimited"] and (part["quantity"] == 0 or part["quantity"] < threshold):
                locations = [dict(row) for row in conn.execute(
                    "SELECT l.name, b.quantity FROM stock_balances b JOIN locations l ON l.id = b.location "
                    "WHERE b.warehouse = ? AND b.component = ? ORDER BY l.name", (warehouse, part["id"])
                )]
                items.append({**part, "effective_threshold": threshold, "locations": locations,
                              "status": "empty" if part["quantity"] == 0 else "low"})
        return {"default_threshold": default, "items": items}


@app.patch(PATH + "/stock-settings")
def set_warehouse_threshold(warehouse: int, form: WarehouseSettings, credentials=Depends(bearer)):
    with db(write=True) as conn:
        membership(conn, warehouse, account(conn, credentials), owner=True)
        conn.execute("UPDATE warehouses SET default_threshold = ? WHERE id = ?", (form.default_threshold, warehouse))
        return form


@app.patch(PART)
def edit_part(warehouse: int, component: int, form: ComponentInput, credentials=Depends(bearer)):
    with db(write=True) as conn:
        stock_editor(conn, warehouse, credentials)
        current = read_part(conn, warehouse, component)
        values = component_fields(form)
        values["sku"] = form.sku or current["sku"]
        assignments = ", ".join(f"{field} = :{field}" for field in values)
        try:
            conn.execute(f"UPDATE components SET {assignments} WHERE warehouse = :warehouse AND id = :component",
                         {**values, "warehouse": warehouse, "component": component})
        except sqlite3.IntegrityError as error:
            raise HTTPException(409, "仓内料号或商城编号已存在") from error
        return read_part(conn, warehouse, component)


@app.patch(PART + "/alerts")
def set_alerts(warehouse: int, component: int, form: AlertSettings, credentials=Depends(bearer)):
    with db(write=True) as conn:
        stock_editor(conn, warehouse, credentials)
        read_part(conn, warehouse, component)
        conn.execute("UPDATE components SET threshold = ?, alerts = ? WHERE warehouse = ? AND id = ?",
                     (form.threshold, form.alerts, warehouse, component))
        return read_part(conn, warehouse, component)


@app.patch(PART + "/archive")
def archive_part(warehouse: int, component: int, form: Archive, credentials=Depends(bearer)):
    with db(write=True) as conn:
        stock_editor(conn, warehouse, credentials)
        read_part(conn, warehouse, component)
        if form.archived and conn.execute(
            "SELECT 1 FROM stock_balances WHERE warehouse = ? AND component = ? AND quantity > 0",
            (warehouse, component),
        ).fetchone():
            raise HTTPException(409, "请先处理各库位余额，再归档此元件")
        conn.execute("UPDATE components SET archived = ? WHERE warehouse = ? AND id = ?",
                     (form.archived, warehouse, component))
        return read_part(conn, warehouse, component)


@app.delete(PART, status_code=204)
def remove_part(warehouse: int, component: int, credentials=Depends(bearer)):
    with db(write=True) as conn:
        stock_editor(conn, warehouse, credentials)
        read_part(conn, warehouse, component)
        key = (warehouse, component)
        used = conn.execute(
            "SELECT 1 FROM stock_movements WHERE warehouse = ? AND component = ? UNION ALL "
            "SELECT 1 FROM stock_balances WHERE warehouse = ? AND component = ? AND quantity > 0 LIMIT 1", (*key, *key)
        ).fetchone()
        if used:
            raise HTTPException(409, "此元件已有库存或流水，请改用归档")
        conn.execute("DELETE FROM stock_balances WHERE warehouse = ? AND component = ?", key)
        try:
            conn.execute("DELETE FROM components WHERE warehouse = ? AND id = ?", key)
        except sqlite3.IntegrityError as error:
            raise HTTPException(409, "此元件已有单据引用，请改用归档") from error
    return Response(status_code=204)


@app.post(PART + "/count")
def count_stock(warehouse: int, component: int, form: Count, credentials=Depends(bearer)):
    with db(write=True) as conn:
        actor = stock_editor(conn, warehouse, credentials)
        action, stored = previous_action(conn, warehouse, actor, component, "count", form)
        if stored is not None:
            return stored
        part = read_part(conn, warehouse, component, active=True)
        if part["unlimited"]:
            raise HTTPException(409, "常备散料请通过切回计数重新实盘")
        check_locations(conn, warehouse, [form.location])
        key = (warehouse, component, form.location)
        before = stock_quantity(conn, key)
        if before != form.expected:
            raise HTTPException(409, f"盘点前为 {form.expected} 件，最新 {before} 件，实盘 {form.quantity} 件。请刷新后重新确认")
        delta = form.quantity - before
        result = write_stock(conn, key, actor, str(uuid4()), delta, "实物盘点", "", "count") if delta else {
            "id": None, "balance": before,
        }
        return store_action(conn, action, result)


@app.post(PART + "/transfer")
def transfer_stock(warehouse: int, component: int, form: Transfer, credentials=Depends(bearer)):
    with db(write=True) as conn:
        actor = stock_editor(conn, warehouse, credentials)
        action, stored = previous_action(conn, warehouse, actor, component, "transfer", form)
        if stored is not None:
            return stored
        part = read_part(conn, warehouse, component, active=True)
        if form.source == form.destination:
            raise HTTPException(422, "转出和转入库位必须不同")
        check_locations(conn, warehouse, [form.source, form.destination])
        reference = f"MOVE-{form.operation_key}"
        results = [write_stock(
            conn, (warehouse, component, location), actor, str(uuid4()), delta, "库位移动", reference,
            "transfer", not part["unlimited"],
        ) for location, delta in ((form.source, -form.quantity), (form.destination, form.quantity))]
        return store_action(conn, action, {"reference": reference, "source": results[0], "destination": results[1]})


@app.post(PART + "/count-mode")
def change_count_mode(warehouse: int, component: int, form: ModeChange, credentials=Depends(bearer)):
    with db(write=True) as conn:
        actor = stock_editor(conn, warehouse, credentials)
        action, stored = previous_action(conn, warehouse, actor, component, "mode", form)
        if stored is not None:
            return stored
        part = read_part(conn, warehouse, component, active=True)
        unlimited = form.mode == "unlimited"
        if bool(part["unlimited"]) == unlimited:
            raise HTTPException(409, "该元件已处于所选计数模式，请刷新档案")
        if not unlimited:
            counts = {entry.location: entry.quantity for entry in form.counts}
            check_locations(conn, warehouse, counts)
            known = {row["location"] for row in conn.execute(
                "SELECT location FROM stock_balances WHERE warehouse = ? AND component = ?", (warehouse, component)
            )}
            if len(counts) != len(form.counts) or not known <= counts.keys() or not counts:
                raise HTTPException(422, "切回计数前须实盘所有曾使用的库位，包括零件的库位")
            for location, quantity in counts.items():
                key = (warehouse, component, location)
                delta = quantity - stock_quantity(conn, key)
                if delta:
                    write_stock(conn, key, actor, str(uuid4()), delta, "恢复计数时实盘", "", "count")
        conn.execute("UPDATE components SET unlimited = ? WHERE warehouse = ? AND id = ?", (unlimited, warehouse, component))
        return store_action(conn, action, {"unlimited": unlimited})
