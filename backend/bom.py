"""Original BOM sources, column mapping, shared stock simulation and issue documents."""

import base64
import binascii
import csv
import io
import json
import re
import time
from collections import defaultdict
from hashlib import sha256
from pathlib import PurePath
from typing import Annotated, Literal
from uuid import UUID, uuid4
from zipfile import BadZipFile, ZipFile

from fastapi import Depends, HTTPException
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from pydantic import BaseModel, ConfigDict, Field

from .intake import json_text, public_part, warehouse_locations
from .main import (
    MAX_STOCK, account, app, bearer, db, membership, stock_editor, warehouse_components, write_stock,
)
from .matching import footprint_relation, identity, search_components, terms

PATH = "/api/warehouses/{warehouse}/bom"
MAX_FILE = 5 * 1024 * 1024
MAX_ROWS = 2500
MAX_COLUMNS = 80
ALIASES = {
    "refs": ("位号", "参考标号", "designator", "designators", "reference", "references", "ref", "refdes"),
    "quantity": ("数量", "单板用量", "用量", "qty", "quantity", "count"),
    "sku": ("仓内料号", "内部料号", "internal sku", "sku"),
    "catalog_code": ("c编号", "立创编号", "商品编号", "立创商城编号", "lcsc part", "lcsc part #", "lcsc", "jlcpcb part #"),
    "model": ("型号", "制造商料号", "制造商零件编号", "器件型号", "mpn", "manufacturer part", "manufacturer part number"),
    "manufacturer": ("品牌", "厂家", "制造商", "manufacturer", "brand", "mfr"),
    "name": ("名称", "元件名称", "品名", "description", "name", "comment"),
    "value": ("规格", "值", "参数", "value", "spec", "specification"),
    "footprint": ("封装", "封装规格", "footprint", "package"),
    "dnp": ("不贴装", "不装", "dnp", "dnl", "do not populate", "exclude"),
    "spares": ("备损", "备损件数", "spares", "extra"),
    "drawing": ("图号", "图号版本", "drawing", "drawing number", "revision"),
}
Column = Literal["refs", "quantity", "sku", "catalog_code", "model", "manufacturer", "name", "value", "footprint", "dnp", "spares", "drawing"]


class SourceInput(BaseModel):
    name: str = Field(min_length=1, max_length=240)
    data: str = Field(max_length=7_000_000)


class Procurement(BaseModel):
    minimum: int | None = Field(default=None, strict=True, ge=1, le=MAX_STOCK)
    multiple: int | None = Field(default=None, strict=True, ge=1, le=MAX_STOCK)
    store_stock: int | None = Field(default=None, strict=True, ge=0, le=MAX_STOCK)


class Decision(BaseModel):
    component: int | None = Field(default=None, gt=0)
    substitute: int | None = Field(default=None, gt=0)
    substitute_quantity: int = Field(default=0, strict=True, ge=0, le=MAX_STOCK)
    substitute_note: str = Field(default="", max_length=300)
    quantity: int | None = Field(default=None, strict=True, ge=0, le=MAX_STOCK)
    location: int | None = Field(default=None, gt=0)
    allocations: dict[Annotated[int, Field(gt=0)], Annotated[int, Field(strict=True, ge=1, le=MAX_STOCK)]] = Field(
        default_factory=dict, max_length=100
    )
    verified_unlimited: bool = False
    catalog_code: str = Field(default="", max_length=32, pattern=r"^(?:[Cc][0-9]+)?$")
    catalog_url: str = Field(default="", max_length=500, pattern=r"^(?:https://item\.szlcsc\.com/[0-9]+\.html(?:[?#][^\s]*)?)?$")
    purchase: Procurement | None = None


class Settings(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    source: UUID
    sheet: str = Field(min_length=1, max_length=120)
    header: int = Field(ge=1, le=MAX_ROWS)
    mapping: dict[Column, int] = Field(max_length=len(ALIASES))
    boards: int = Field(default=1, strict=True, ge=1, le=100_000)
    batch_total: bool = False
    preference: Literal["stock", "stock_only", "neutral"] = "stock"
    decisions: dict[int, Decision] = Field(default_factory=dict, max_length=MAX_ROWS)


class PreviewInput(Settings):
    version: int = Field(default=0, ge=0)


class ConfirmInput(BaseModel):
    version: int = Field(gt=0)
    operation_key: UUID
    snapshot: str = Field(pattern=r"^[a-f0-9]{64}$")


class TemplateInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=80)
    mapping: dict[Column, int] = Field(max_length=len(ALIASES))


def clean_cell(value):
    return "" if value is None else str(value).strip()


def checked_rows(source):
    rows = []
    for index, values in enumerate(source, 1):
        if index > MAX_ROWS or len(values) > MAX_COLUMNS or any(len(str(value or "")) > 3000 for value in values):
            raise HTTPException(422, f"每张 BOM 最多 {MAX_ROWS} 行、{MAX_COLUMNS} 列，每个单元格最多 3000 字")
        rows.append([clean_cell(cell) for cell in values])
    while rows and not any(rows[-1]):
        rows.pop()
    return rows


def parse_source(name, content):
    try:
        if name.lower().endswith(".xlsx"):
            with ZipFile(io.BytesIO(content)) as archive:
                if len(archive.infolist()) > 500 or sum(entry.file_size for entry in archive.infolist()) > 40 * 1024 * 1024:
                    raise HTTPException(422, "工作簿解压后尺寸过大")
            book = load_workbook(io.BytesIO(content), read_only=True, data_only=True, keep_links=False)
            try:
                if len(book.worksheets) > 20:
                    raise HTTPException(422, "单份 BOM 最多支持 20 张工作表")
                sheets = {}
                for sheet in book.worksheets:
                    if (sheet.max_row or 0) > MAX_ROWS or (sheet.max_column or 0) > MAX_COLUMNS:
                        raise HTTPException(422, f"工作表最多 {MAX_ROWS} 行、{MAX_COLUMNS} 列")
                    sheets[sheet.title] = checked_rows(sheet.values)
            finally:
                book.close()
        elif name.lower().endswith(".csv"):
            encodings = ("utf-16",) if content.startswith((b"\xff\xfe", b"\xfe\xff")) else ("utf-8-sig", "gb18030")
            for encoding in encodings:
                try:
                    original = content.decode(encoding)
                    break
                except UnicodeDecodeError:
                    continue
            else:
                raise HTTPException(422, "无法识别 CSV 编码")
            try:
                dialect = csv.Sniffer().sniff(original[:8192], delimiters=",;\t")
            except csv.Error:
                dialect = csv.excel
            sheets = {"CSV": checked_rows(csv.reader(io.StringIO(original, newline=""), dialect))}
        else:
            raise HTTPException(422, "请选择 CSV 或 XLSX 文件")
    except (BadZipFile, InvalidFileException, csv.Error, ValueError, KeyError, OSError, SyntaxError) as error:
        raise HTTPException(422, "无法读取 BOM，请核对文件格式和内容") from error
    sheets = {label: rows for label, rows in sheets.items() if rows}
    if not sheets:
        raise HTTPException(422, "BOM 中没有可读取的内容")
    return sheets


def guess_columns(headers):
    names = [identity(label) for label in headers]
    return {key: next(i for i, name in enumerate(names) if name in aliases)
            for key, aliases in ALIASES.items() if any(name in aliases for name in names)}


def source_summary(source, parsed):
    descriptions = []
    for name, rows in parsed.items():
        header, mapping = max(((i + 1, guess_columns(row)) for i, row in enumerate(rows[:30])),
                              key=lambda found: len(found[1]))
        descriptions.append({"name": name, "count": len(rows), "header": header, "mapping": mapping,
                             "columns": max(map(len, rows)), "sample": rows[:50]})
    return {"id": source["id"], "name": source["name"], "sheets": descriptions}


def get_source(conn, warehouse, source):
    saved = conn.execute("SELECT * FROM bom_sources WHERE warehouse = ? AND id = ?", (warehouse, str(source))).fetchone()
    if saved is None:
        raise HTTPException(404, "当前仓库中没有此 BOM 原文件")
    return saved


@app.post(PATH + "/sources", status_code=201)
def upload_source(warehouse: int, form: SourceInput, credentials=Depends(bearer)):
    with db() as conn:
        stock_editor(conn, warehouse, credentials)
    try:
        raw = base64.b64decode(form.data, validate=True)
    except binascii.Error as error:
        raise HTTPException(422, "文件编码无效") from error
    if len(raw) > MAX_FILE:
        raise HTTPException(422, "BOM 文件最大支持 5 MB")
    name = PurePath(form.name.replace("\\", "/")).name
    parsed = parse_source(name, raw)
    source = str(uuid4())
    with db(write=True) as conn:
        stock_editor(conn, warehouse, credentials)
        conn.execute("INSERT INTO bom_sources VALUES (?, ?, ?, ?)", (source, warehouse, name, raw))
    return source_summary({"id": source, "name": name}, parsed)


@app.get(PATH + "/sources/{source}")
def open_source(warehouse: int, source: UUID, original: bool = False, credentials=Depends(bearer)):
    with db() as conn:
        membership(conn, warehouse, account(conn, credentials))
        saved = get_source(conn, warehouse, source)
        if original:
            return {"name": saved["name"], "data": base64.b64encode(saved["content"]).decode()}
        return source_summary(saved, parse_source(saved["name"], saved["content"]))


@app.get(PATH + "/templates")
def get_templates(warehouse: int, credentials=Depends(bearer)):
    with db() as conn:
        membership(conn, warehouse, account(conn, credentials))
        return [{"name": row["name"], "mapping": json.loads(row["mapping"])} for row in conn.execute(
            "SELECT name, mapping FROM bom_mapping_templates WHERE warehouse = ? ORDER BY name", (warehouse,)
        )]


@app.post(PATH + "/templates")
def save_template(warehouse: int, form: TemplateInput, credentials=Depends(bearer)):
    check_mapping(form.mapping, MAX_COLUMNS)
    with db(write=True) as conn:
        stock_editor(conn, warehouse, credentials)
        conn.execute(
            "INSERT INTO bom_mapping_templates VALUES (?, ?, ?) ON CONFLICT(warehouse, name) DO UPDATE SET mapping=excluded.mapping",
            (warehouse, form.name, json_text(form.mapping)),
        )
    return form


def check_mapping(mapping, columns):
    if any(index < 0 or index >= columns for index in mapping.values()) or len(set(mapping.values())) != len(mapping):
        raise HTTPException(422, "列映射越界或同一列被重复使用")


def get_batch(conn, warehouse, batch):
    saved = conn.execute("SELECT * FROM bom_batches WHERE warehouse = ? AND id = ?", (warehouse, str(batch))).fetchone()
    if saved is None:
        raise HTTPException(404, "当前仓库中没有此 BOM 批次")
    return dict(saved)


def batch_details(batch):
    return {key: (json.loads(batch[key]) if batch[key] is not None else None)
            if key in {"settings", "receipt", "reversal"} else batch[key]
            for key in ("id", "version", "updated", "settings", "receipt", "reversal")}


@app.get(PATH + "/batches")
def list_batches(warehouse: int, credentials=Depends(bearer)):
    with db() as conn:
        membership(conn, warehouse, account(conn, credentials))
        return [dict(row) for row in conn.execute(
            "SELECT b.id, b.updated, s.name, b.receipt IS NOT NULL AS issued, b.reversal IS NOT NULL AS reversed "
            "FROM bom_batches b JOIN bom_sources s ON b.source = s.id WHERE b.warehouse = ? ORDER BY b.updated DESC LIMIT 50",
            (warehouse,),
        )]


@app.get(PATH + "/batches/{batch}")
def open_batch(warehouse: int, batch: UUID, credentials=Depends(bearer)):
    with db() as conn:
        membership(conn, warehouse, account(conn, credentials))
        saved = get_batch(conn, warehouse, batch)
        return {"batch": batch_details(saved), "plan": calculate_plan(conn, warehouse, saved) if not saved["receipt"] else None}


def valid_integer(raw):
    return int(raw.split(".")[0]) if re.fullmatch(r"[0-9]{1,10}(?:\.0+)?", raw) else None


def decode_requirements(rows, settings):
    mapping = settings.mapping
    check_mapping(mapping, max(map(len, rows)))
    if settings.header >= len(rows) or not mapping:
        raise HTTPException(422, "请核对表头和列映射")
    ref_counts = defaultdict(int)
    parsed = []
    for index, row in enumerate(rows[settings.header:], settings.header + 1):
        if not any(row):
            continue
        values = {field: row[column] for field, column in mapping.items() if column < len(row)}
        dnp = identity(values.get("dnp")) in {"1", "yes", "true", "y", "x", "dnp", "dnl", "不贴装", "不计入", "不焊", "dnf"}
        refs = [identity(ref) for ref in re.split(r"[,，;；\s]+", values.get("refs", "")) if ref]
        if not dnp:
            for ref in refs:
                ref_counts[ref] += 1
        parsed.append((index, row, values, dnp, refs))
    return parsed, ref_counts


def allocation_for(component, requested, decision, by_balance, locations, *, substitute=False):
    if not component or not requested:
        return [], 0
    online = by_balance[component["id"]]
    untracked = bool(component["unlimited"])
    preferred = decision.location if not substitute else None
    manual = decision.allocations if not substitute else {}
    available = list(online) if not preferred else [preferred]
    if untracked:
        if not decision.verified_unlimited:
            return [], 0
        available = [preferred] if preferred else available or list(locations)
        if not available:
            return [], 0
        available = available[:1]
    if manual:
        available = list(manual)
    results = []
    remaining = requested
    for location in sorted(available, key=lambda key: (locations.get(key, ""), key)):
        if location not in locations:
            continue
        before = online.get(location, 0)
        limit = min(remaining, manual.get(location, remaining))
        amount = limit if untracked else min(limit, before)
        if not amount:
            continue
        after = before - amount if not untracked else None
        results.append({"component": component["id"], "sku": component["sku"], "name": component["name"],
                        "location": location, "location_name": locations[location], "quantity": amount,
                        "before": None if untracked else before, "after": after, "counted": not untracked,
                        "substitute": substitute})
        if not untracked:
            online[location] = after
        remaining -= amount
        if not remaining:
            break
    return results, requested - remaining


def substitution_conflicts(original, candidate, required):
    conflicts = []
    footprint = identity(required.get("footprint") or (original or {}).get("footprint"))
    actual = identity(candidate.get("footprint"))
    if footprint and actual and footprint_relation(footprint, actual) == "different":
        conflicts.append("封装不同")
    drawing = identity(required.get("drawing"))
    actual_drawing = identity(candidate.get("drawing"))
    if drawing and actual_drawing and drawing != actual_drawing:
        conflicts.append("图号版本不同")
    known = terms((original or {}).get("specs"))[1]
    wanted = terms(required.get("value"))[1]
    actual_values = terms(candidate.get("specs"))[1]
    for dimension, values in {**known, **wanted}.items():
        if dimension in actual_values and values.isdisjoint(actual_values[dimension]):
            conflicts.append(f"{dimension} 参数不同")
    return conflicts


def compact_candidate(part):
    return {**public_part(part), "match": part["match"]}


def purchase_amount(item):
    fields = item["store"] or {}
    minimum = fields.get("minimum") or 1
    multiple = fields.get("multiple") or 1
    amount = max(minimum, item["gap"])
    return ((amount + multiple - 1) // multiple) * multiple


def calculate_plan(conn, warehouse, batch):
    settings = Settings.model_validate_json(batch["settings"])
    source = get_source(conn, warehouse, settings.source)
    workbook = parse_source(source["name"], source["content"])
    if settings.sheet not in workbook:
        raise HTTPException(422, "工作表不存在")
    parsed, ref_counts = decode_requirements(workbook[settings.sheet], settings)
    parts = warehouse_components(conn, warehouse)
    parts_by_id = {part["id"]: part for part in parts}
    locations = warehouse_locations(conn, warehouse)
    by_balance = defaultdict(dict)
    for saved in conn.execute("SELECT component, location, quantity FROM stock_balances WHERE warehouse = ?", (warehouse,)):
        by_balance[saved["component"]][saved["location"]] = saved["quantity"]
    catalog = {row["code"]: {**json.loads(row["details"]), "updated": row["updated"]} for row in conn.execute(
        "SELECT code, details, updated FROM bom_catalog_cache WHERE warehouse = ?", (warehouse,)
    )}
    plan, purchase, references = [], {}, set()
    for index, raw, values, dnp, refs in parsed:
        decision = settings.decisions.get(index, Decision())
        if dnp:
            plan.append({"line": index, "raw": raw, "values": values, "status": "dnp", "needed": 0, "gap": 0})
            continue
        messages = []
        number = valid_integer(values.get("quantity", ""))
        spare = valid_integer(values.get("spares", "") or "0")
        if decision.quantity is not None:
            needed = decision.quantity
            basis = "人工填写本批需求"
        elif spare is None or (number is None and (not refs or values.get("quantity"))) or any(
            ref_counts[ref] > 1 or re.search(r"[-~～]", ref) for ref in refs
        ) or (number is not None and refs and not settings.batch_total and number != len(refs)):
            needed = None
            basis = "请核对数量、备损和位号，再填写本批需求"
        else:
            needed = (number if number is not None else len(refs)) * (1 if settings.batch_total else settings.boards) + spare
            basis = "数量列" if number is not None else "由位号数推算"
        if needed is not None and needed > MAX_STOCK:
            needed, basis = None, "本批需求超过系统上限"
        wanted = {key: values[key] for key in ("sku", "catalog_code", "manufacturer", "model", "footprint", "drawing") if values.get(key)}
        if decision.catalog_code and not any(wanted.get(key) for key in ("sku", "catalog_code", "model", "drawing")):
            wanted["catalog_code"] = decision.catalog_code
        query = " ".join(values.get(key, "") for key in ("name", "value")).strip()[:350]
        if not query and not wanted:
            candidates = []
        else:
            candidates = search_components(query, parts, wanted)
        if settings.preference != "neutral":
            # Stable sort keeps identity and conflicts ahead of availability.
            candidates.sort(key=lambda part: (not part["match"]["exact"], bool(part["match"]["conflicts"]),
                           len(part["match"]["unknown"]), not bool(part["unlimited"] or part["quantity"])))
        exact = [part for part in candidates if part["match"]["exact"]]
        component = parts_by_id.get(decision.component) if decision.component else exact[0] if len(exact) == 1 else None
        substitute = parts_by_id.get(decision.substitute)
        if component and decision.component:
            compatibility = substitution_conflicts(None, component, values)
            if compatibility:
                messages.extend(compatibility)
                component = None
        if decision.component and not component:
            messages.append("所选原料已不可用或与规格冲突")
        if decision.location and decision.location not in locations:
            messages.append("所选库位不属于当前仓库")
        if decision.allocations.keys() - locations.keys():
            messages.append("手动分配包含不属于当前仓库的库位")
        if component:
            references.add(component["id"])
        if substitute:
            references.add(substitute["id"])
        conflicts = substitution_conflicts(component, substitute, values) if substitute else []
        if conflicts:
            messages.extend(f"替代料{conflict}" for conflict in conflicts)
        approved = bool(substitute and component and substitute["id"] != component["id"]
                        and not conflicts and decision.substitute_note.strip() and decision.substitute_quantity > 0)
        if decision.substitute and not approved:
            messages.append("替代需指定不同原料、核对规格并填写批准依据及件数")
        if decision.substitute_quantity > (needed or 0):
            messages.append("批准替代量超过本批需求")
            approved = False
        substitute_requested = decision.substitute_quantity if approved else 0
        alternate, alternate_covered = allocation_for(substitute, substitute_requested, decision, by_balance, locations, substitute=True)
        original_required = (needed or 0) - alternate_covered
        if decision.allocations and sum(decision.allocations.values()) != original_required:
            messages.append(f"手动分配的件数须等于原料拟领 {original_required} 件")
        original, original_covered = allocation_for(component, original_required,
                                                    decision, by_balance, locations)
        if any(part and part["unlimited"] for part in (component, substitute if approved else None)) and not decision.verified_unlimited:
            messages.append("常备散料，需核对实物")
        gap = max(0, needed - original_covered - alternate_covered) if needed is not None else None
        status = "review" if needed is None or (needed and not component) or messages else "short" if gap else "ready"
        line = {
            "line": index, "raw": raw, "values": values, "needed": needed, "basis": basis, "gap": gap, "status": status,
            "part": public_part(component) if component else None,
            "candidates": [compact_candidate(part) for part in candidates
                           if settings.preference != "stock_only" or part["quantity"] or part["unlimited"] or part["match"]["exact"]][:20],
            "original_covered": original_covered, "substitute_covered": alternate_covered,
            "adjustments": original + alternate, "messages": messages, "approved": decision.substitute_note if approved else "",
        }
        plan.append(line)
        if gap or (needed and component):
            code = (decision.catalog_code or ((component or {}).get("catalog_code")) or values.get("catalog_code", "")).upper()
            store = catalog.get(code)
            if decision.purchase and store is None:
                store = decision.purchase.model_dump(exclude_none=True)
            href = decision.catalog_url or (store or {}).get("catalog_url") or (component or {}).get("catalog_url", "")
            part_key = code or (f"part:{component['id']}" if component else f"line:{index}")
            label = (component or {}).get("name") or values.get("name") or values.get("model") or code or f"第 {index} 行"
            purchase_line = purchase.setdefault(part_key, {
                "name": label, "sku": (component or {}).get("sku") or values.get("sku", ""), "catalog_code": code,
                "catalog_url": href, "query": code or " ".join(filter(None, (values.get("model"), values.get("value"),
                                                                           values.get("footprint")))) or label,
                "needed": 0, "covered": 0, "gap": 0, "lines": [],
                "drawing": (component or {}).get("drawing", ""), "supplier": (component or {}).get("supplier", ""),
                "store": store,
            })
            if store:
                purchase_line["store"] = store
            if href:
                purchase_line["catalog_url"] = href
            purchase_line["needed"] += needed
            purchase_line["covered"] += original_covered + alternate_covered
            purchase_line["gap"] += gap or 0
            purchase_line["lines"].append(index)
    stable = [{key: row.get(key) for key in ("line", "needed", "status", "part", "adjustments", "approved")}
              for row in plan]
    return {
        "rows": plan, "purchase": [{**item, "suggested": purchase_amount(item)} for item in purchase.values() if item["gap"]],
        "ready": bool(any(row.get("adjustments") for row in plan)) and all(
            row["status"] in {"ready", "dnp"} for row in plan
        ),
        "references": sorted(references),
        "snapshot": sha256(json_text({"version": batch["version"], "plan": stable}).encode()).hexdigest(),
    }


@app.post(PATH + "/batches/{batch}")
def save_batch(warehouse: int, batch: UUID, form: PreviewInput, credentials=Depends(bearer)):
    with db(write=True) as conn:
        actor = stock_editor(conn, warehouse, credentials)
        get_source(conn, warehouse, form.source)
        payload = json_text(form.model_dump(mode="json", exclude={"version"}))
        stamp = int(time.time())
        previous_decisions = {}
        if form.version == 0:
            conn.execute(
                "INSERT INTO bom_batches(id, warehouse, source, actor, updated, settings) VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT DO NOTHING", (str(batch), warehouse, str(form.source), actor, stamp, payload)
            )
            saved = get_batch(conn, warehouse, batch)
            if saved["version"] != 1 or saved["settings"] != payload or saved["receipt"]:
                raise HTTPException(409, "批次已变更，请重新打开")
        else:
            saved = get_batch(conn, warehouse, batch)
            if saved["source"] != str(form.source) or saved["receipt"] or (
                saved["version"] != form.version
                and not (saved["version"] == form.version + 1 and saved["settings"] == payload)
            ):
                raise HTTPException(409, "批次已变更，请重新打开")
            previous_decisions = Settings.model_validate_json(saved["settings"]).decisions
            if saved["settings"] != payload:
                conn.execute("UPDATE bom_batches SET settings = ?, version = version + 1, updated = ? WHERE id = ?",
                             (payload, stamp, str(batch)))
        saved = get_batch(conn, warehouse, batch)
        for line, decision in form.decisions.items():
            previous = previous_decisions.get(line, Decision())
            verified = (decision.catalog_code, decision.catalog_url, decision.purchase)
            earlier = (previous.catalog_code, previous.catalog_url, previous.purchase)
            if decision.catalog_code and decision.purchase and verified != earlier:
                existing = conn.execute("SELECT details FROM bom_catalog_cache WHERE warehouse = ? AND code = ?",
                                        (warehouse, decision.catalog_code.upper())).fetchone()
                fields = json.loads(existing["details"]) if existing else {}
                fields.update(decision.purchase.model_dump(exclude_none=True))
                if decision.catalog_url:
                    fields["catalog_url"] = decision.catalog_url
                if fields:
                    conn.execute(
                        "INSERT INTO bom_catalog_cache VALUES (?, ?, ?, ?) ON CONFLICT(warehouse, code) "
                        "DO UPDATE SET details = excluded.details, updated = excluded.updated WHERE details != excluded.details",
                        (warehouse, decision.catalog_code.upper(), json_text(fields), int(time.time()))
                    )
        plan = calculate_plan(conn, warehouse, saved)
        conn.execute("DELETE FROM bom_component_refs WHERE warehouse = ? AND batch = ?", (warehouse, str(batch)))
        conn.executemany("INSERT INTO bom_component_refs VALUES (?, ?, ?)",
                         [(warehouse, str(batch), component) for component in plan["references"]])
        return {"batch": batch_details(saved), "plan": plan}


@app.post(PATH + "/batches/{batch}/confirm")
def confirm_batch(warehouse: int, batch: UUID, form: ConfirmInput, credentials=Depends(bearer)):
    with db(write=True) as conn:
        actor = stock_editor(conn, warehouse, credentials)
        saved = get_batch(conn, warehouse, batch)
        request = json_text(form.model_dump(mode="json"))
        if saved["receipt"]:
            if saved["confirmed_request"] == request:
                return batch_details(saved)
            raise HTTPException(409, "本批领料已入账，请打开原单据")
        if saved["version"] != form.version:
            raise HTTPException(409, "草稿版本已变更，请重新核对")
        plan = calculate_plan(conn, warehouse, saved)
        if plan["snapshot"] != form.snapshot:
            raise HTTPException(409, "库存或匹配资料已变化，请重新试算")
        if not plan["ready"]:
            raise HTTPException(409, "请先清除待复核行并补齐缺口")
        reference = f"LL-{batch.hex[:12].upper()}"
        lines = []
        for row in plan["rows"]:
            for allocation in row.get("adjustments", []):
                entry = write_stock(conn, (warehouse, allocation["component"], allocation["location"]), actor,
                                    str(uuid4()), -allocation["quantity"], "BOM 领料", reference, "bom",
                                    allocation["counted"])
                lines.append({**allocation, "line": row["line"], "approved": row["approved"], "movement": entry["id"]})
        conn.execute(
            "UPDATE bom_batches SET receipt = ?, confirmed_request = ?, updated = ? WHERE id = ?",
            (json_text({"number": reference, "actor": actor, "lines": lines}), request, int(time.time()), str(batch))
        )
        return batch_details(get_batch(conn, warehouse, batch))


@app.post(PATH + "/batches/{batch}/reverse")
def reverse_batch(warehouse: int, batch: UUID, credentials=Depends(bearer)):
    with db(write=True) as conn:
        actor = stock_editor(conn, warehouse, credentials)
        saved = get_batch(conn, warehouse, batch)
        if not saved["receipt"]:
            raise HTTPException(409, "领料单尚未入账")
        if saved["reversal"]:
            return batch_details(saved)
        receipt = json.loads(saved["receipt"])
        recorded = []
        for allocation in reversed(receipt["lines"]):
            entry = write_stock(conn, (warehouse, allocation["component"], allocation["location"]), actor,
                                str(uuid4()), allocation["quantity"], "撤销 BOM 领料", receipt["number"],
                                "reversal", allocation["counted"])
            recorded.append(entry["id"])
        conn.execute(
            "UPDATE bom_batches SET reversal = ?, updated = ? WHERE id = ?",
            (json_text({"actor": actor, "movements": recorded}), int(time.time()), str(batch))
        )
        return batch_details(get_batch(conn, warehouse, batch))
