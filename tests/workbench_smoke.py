"""Acceptance for inventory maintenance and the non-AI BOM workbench."""

from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from uuid import uuid4

from openpyxl import Workbook

from warehouse_smoke import call, register


def main():
    owner, editor, reader = (register()["token"] for _ in range(3))
    warehouse = call("/warehouses", 201, owner, "POST", {"name": "BOM 验收仓"})
    other = call("/warehouses", 201, owner, "POST", {"name": "告罄隔离仓"})
    home = f"/warehouses/{warehouse['id']}"
    remote = f"/warehouses/{other['id']}"
    bom = home + "/bom"
    for token, role in ((editor, "editor"), (reader, "reader")):
        invite = call(home + "/invites", 201, owner, "POST", {"role": role})
        call("/invites/join", 200, token, "POST", {"code": invite["code"]})
    a3, b2 = [call(home + "/locations", 201, owner, "POST", {"name": label})["id"] for label in ("A3", "B2")]

    def part(sku, path=home, **fields):
        return call(path + "/components", 201, owner, "POST", {"name": sku, "sku": sku, **fields})["id"]

    def movement(part_id, quantity, location=a3, operation="receipt"):
        return call(home + "/stock-movements", 201, editor, "POST", {
            "component": part_id, "location": location, "quantity": quantity, "operation": operation,
            "operation_key": str(uuid4()), "reason": "工作台验收",
        })

    def balances(part_id):
        return {row["id"]: row["quantity"] for row in call(f"{home}/components/{part_id}/balances", token=reader)}

    def operation(part_id, action, data, status=200, token=editor):
        return call(f"{home}/components/{part_id}/{action}", status, token, "POST",
                    {"operation_key": str(uuid4()), **data})

    def alerts(path=home):
        return {row["sku"]: row for row in call(path + "/stock-alerts", token=owner)["items"]}

    counts_part = part("COUNT")
    part("COUNT", remote)
    movement(counts_part, 4)
    movement(counts_part, 5, b2)
    call(home + "/stock-settings", 403, editor, "PATCH", {"default_threshold": 10})
    call(home + "/stock-settings", token=owner, method="PATCH", body={"default_threshold": 10})
    assert alerts()["COUNT"]["status"] == "low" and len(alerts()["COUNT"]["locations"]) == 2
    assert alerts(remote)["COUNT"]["status"] == "empty"
    movement(counts_part, 1)
    assert "COUNT" not in alerts()
    operation(counts_part, "count", {"location": a3, "expected": 4, "quantity": 3}, 409)
    document = {"operation_key": str(uuid4()), "source": a3, "destination": b2, "quantity": 2}
    transfer = f"{home}/components/{counts_part}/transfer"
    assert call(transfer, token=editor, method="POST", body=document) == call(transfer, token=editor, method="POST", body=document)
    assert balances(counts_part) == {a3: 3, b2: 7}
    operation(counts_part, "count", {"location": a3, "expected": 3, "quantity": 0})
    operation(counts_part, "count-mode", {"mode": "unlimited"})
    assert "COUNT" not in alerts()
    movement(counts_part, 200, b2, "issue")
    assert balances(counts_part) == {a3: 0, b2: 7}
    assert not call(home + "/stock-movements", token=reader)["items"][0]["counted"]
    operation(counts_part, "count-mode", {"mode": "counted", "counts": [{"location": a3, "quantity": 0}]}, 422)
    operation(counts_part, "count-mode", {"mode": "counted", "counts": [
        {"location": a3, "quantity": 0}, {"location": b2, "quantity": 0},
    ]})
    lifecycle = f"{home}/components/{counts_part}"
    call(lifecycle, 409, owner, "DELETE")
    call(lifecycle + "/archive", token=owner, method="PATCH", body={"archived": True})
    assert "COUNT" not in alerts()
    call(lifecycle + "/archive", token=owner, method="PATCH", body={"archived": False})
    assert "COUNT" in alerts()
    call(lifecycle, token=owner, method="PATCH", body={"sku": "COUNT", "name": "实盘件", "aliases": "原件"})
    assert call(home + "/components?q=COUNT", token=owner)["items"][0]["name"] == "实盘件"
    deleted = part("TEMP")
    call(f"{home}/components/{deleted}", 204, owner, "DELETE")

    a = part("R-A", footprint="0603", specs="10k 1%", catalog_code="C777777")
    b = part("R-B", footprint="0603", specs="10 kΩ 1%")
    conflicting = part("R-C", footprint="0805", specs="10 kΩ 1%")
    movement(a, 12)
    movement(b, 5)

    def upload(name, data):
        encoded = b64encode(data).decode()
        value = call(bom + "/sources", 201, editor, "POST", {"name": name, "data": encoded})
        assert call(bom + f"/sources/{value['id']}?original=true", token=reader)["data"] == encoded
        return value

    def setup(source, **edits):
        sheet = source["sheets"][0]
        return {"source": source["id"], "header": sheet["header"], "sheet": sheet["name"], "mapping": sheet["mapping"], **edits}

    def save(settings, route=None, version=0, status=200):
        route = route or (bom + "/batches/" + str(uuid4()))
        return route, call(route, status, editor, "POST", {"version": version, **settings})

    def confirm(route, draft, expected=200, token=editor, key=None):
        return call(route + "/confirm", expected, token, "POST", {
            "version": draft["batch"]["version"], "operation_key": key or str(uuid4()),
            "snapshot": draft["plan"]["snapshot"],
        })

    chinese_csv = "仓内料号,数量,封装,规格,不贴装\nR-A,4,0603,10k,\nR-B,1,0603,10k,DNP\n"
    source = upload("立创.csv", chinese_csv.encode("gb18030"))
    s = setup(source, boards=5)
    route, draft = save(s)
    assert draft["plan"]["rows"][0]["needed"] == 20
    assert draft["plan"]["rows"][1]["status"] == "dnp"
    assert draft["plan"]["purchase"][0]["gap"] == 8
    approval = {"substitute": b, "substitute_quantity": 5, "substitute_note": "已核对封装、阻值、容差与功率",
                "catalog_code": "C777777", "purchase": {"minimum": 10, "multiple": 5, "store_stock": 123}}
    row = str(draft["plan"]["rows"][0]["line"])
    s["decisions"] = {row: approval}
    _, approved = save(s, route, draft["batch"]["version"])
    purchase = approved["plan"]["purchase"][0]
    assert purchase["gap"] == 3 and purchase["suggested"] == 10 and purchase["store"]["store_stock"] == 123
    _, cached = save(setup(source, boards=5, preference="stock_only"))
    assert cached["plan"]["purchase"][0]["store"]["minimum"] == 10
    conflicting_input = {**s, "decisions": {row: {**approval, "substitute": conflicting}}}
    _, bad = save(conflicting_input, route, approved["batch"]["version"])
    assert "替代料封装不同" in bad["plan"]["rows"][0]["messages"]
    movement(a, 10)
    _, ready = save(s, route, bad["batch"]["version"])
    assert ready["plan"]["ready"] and ready["plan"]["rows"][0]["original_covered"] == 15
    confirm(route, ready, 403, token=reader)
    fixed = str(uuid4())
    posted = confirm(route, ready, key=fixed)
    assert confirm(route, ready, key=fixed) == posted
    assert balances(a) == {a3: 7} and balances(b) == {a3: 0}
    assert any(line["approved"] for line in posted["receipt"]["lines"])
    reversed_result = call(route + "/reverse", token=owner, method="POST")
    assert call(route + "/reverse", token=editor, method="POST") == reversed_result
    assert balances(a) == {a3: 22} and balances(b) == {a3: 5}
    operation(a, "transfer", {"source": a3, "destination": b2, "quantity": 4})
    split_options = {**s, "decisions": {row: {**approval, "allocations": {str(a3): 12, str(b2): 3}}}}
    _, split = save(split_options)
    assert split["plan"]["ready"]
    assert [(line["location"], line["quantity"]) for line in split["plan"]["rows"][0]["adjustments"]
            if not line["substitute"]] == [(a3, 12), (b2, 3)]

    kicad = upload("KiCad.csv", b'Reference,Internal SKU,Value,DNP\n"R1,R2",R-A,10k,\nR3,R-A,10k,yes\nR4,R-A,10k,\n')
    kicad_route, kicad_batch = save(setup(kicad, boards=8))
    assert [row["needed"] for row in kicad_batch["plan"]["rows"]] == [16, 0, 8]
    assert kicad_batch["plan"]["purchase"][0]["gap"] == 2
    template = {"name": "KiCad", "mapping": kicad["sheets"][0]["mapping"]}
    call(bom + "/templates", token=editor, method="POST", body=template)
    assert template in call(bom + "/templates", token=reader)
    call(remote + "/bom/sources/" + kicad["id"], 404, owner)
    assert call(kicad_route, token=reader)["batch"]["version"] == 1

    custom = part("WIRE-R2", kind="custom", drawing="DRAW-R2", supplier="本地订制")
    book = Workbook()
    book.active.title = "装配"
    for data in (["自制表"], ["仓内料号", "数量"], ["WIRE-R2", 5]):
        book.active.append(data)
    book.create_sheet("备注").append(["设计资料"])
    out = BytesIO()
    book.save(out)
    xlsx = upload("自制.xlsx", out.getvalue())
    assert len(xlsx["sheets"]) == 2 and xlsx["sheets"][0]["header"] == 2
    custom_settings = setup(xlsx, boards=10, batch_total=True)
    custom_route, empty = save(custom_settings)
    assert empty["plan"]["purchase"][0]["drawing"] == "DRAW-R2"
    call(f"{home}/components/{custom}", 409, owner, "DELETE")
    movement(custom, 3, b2)
    _, shortage = save(custom_settings, custom_route, empty["batch"]["version"])
    assert shortage["plan"]["purchase"][0]["gap"] == 2
    movement(custom, 2, b2)
    _, ready1 = save(custom_settings, custom_route, shortage["batch"]["version"])
    other_route, ready2 = save(custom_settings)

    def concurrent(pair):
        route, batch = pair
        try:
            return confirm(route, batch)
        except AssertionError as failure:
            assert failure.args[0][2] == 409
            return None

    with ThreadPoolExecutor(2) as pool:
        assert sum(result is not None for result in pool.map(concurrent, [(custom_route, ready1), (other_route, ready2)])) == 1
    assert balances(custom) == {b2: 0}
    print("Workbench acceptance passed: stock maintenance, three BOM formats, substitutes, shortages, reversal and concurrent issue")


if __name__ == "__main__":
    main()
