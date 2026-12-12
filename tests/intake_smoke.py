"""Acceptance for warehouse search and saved, partially confirmed arrivals."""

from concurrent.futures import ThreadPoolExecutor
from functools import partial
import sys
from urllib.parse import urlencode
from uuid import uuid4

from warehouse_smoke import add_member, call, register


def main(restart=None):
    peer_call = partial(call, base_url=sys.argv[2]) if len(sys.argv) > 2 else call
    editor_account, reader_account = register(), register()
    owner, editor, reader = register()["token"], editor_account["token"], reader_account["token"]
    warehouse = call("/warehouses", 201, owner, "POST", {"name": "到货验收仓"})
    other = call("/warehouses", 201, owner, "POST", {"name": "同号隔离仓"})
    path = f"/warehouses/{warehouse['id']}"
    foreign = f"/warehouses/{other['id']}"
    add_member(path, owner, editor_account, editor=True)
    add_member(path, owner, reader_account)

    def warehouse_clock(token=owner):
        summary = next(w for w in call("/warehouses", token=token) if w["id"] == warehouse["id"])
        return summary["revision"], summary["updated_ms"]

    initial_revision, initial_time = warehouse_clock()

    def part(name, sku, route=path, **data):
        return call(route + "/components", 201, owner, "POST", {"name": name, "sku": sku, **data})

    a3 = call(path + "/locations", 201, owner, "POST", {"name": "A3"})["id"]
    b2 = call(path + "/locations", 201, owner, "POST", {"name": "B2"})["id"]
    outside = call(foreign + "/locations", 201, owner, "POST", {"name": "A3"})["id"]
    r = part("薄膜电阻", "R-017", catalog_code="C123", manufacturer="甲", model="RC0603-10K-A",
             footprint="0603", specs="10 kΩ 1%")
    r5 = part("厚膜电阻", "R-018", manufacturer="乙", model="RC0603-10K-B", footprint="0603", specs="10k 5%")
    wrong = part("厚膜电阻", "R-110", footprint="0603", specs="110 kΩ 5%")
    private = part("同号私仓件", "R-017", route=foreign, catalog_code="C123")
    connector = part("双排弯脚排针", "P-001")
    capacitor = part("贴片电容", "CAP-001", footprint="0603", specs="100 nF 50 V")
    part("六芯线束 Rev.A", "WIRE-A", kind="custom", drawing="Rev.A")
    for i in range(51):
        part("跨页测试排针", f"PAG-{i:02d}")
    last = part("跨页测试排针", "PIN-LAST", catalog_code="C908")

    def search(query, route=path):
        return call(route + "/components?" + urlencode({"q": query}), token=owner)["items"]

    assert search("弯 排针")[0]["id"] == connector["id"] == search("排针 弯")[0]["id"]
    assert search("0.1 µF 0603 50V")[0]["id"] == capacitor["id"]
    assert search("C908 跨页测试排针")[0]["id"] == last["id"]
    result = {row["id"] for row in search("0603 10k 电阻")}
    assert {r["id"], r5["id"]} <= result and wrong["id"] not in result
    assert search("R-017")[0]["id"] == r["id"] and search("R-017", foreign)[0]["id"] == private["id"]
    assert search("C123")[0]["match"]["exact"]

    movements = path + "/stock-movements"
    balance = f"{path}/components/{r['id']}/balances"

    def receipt(quantity=12, location=a3):
        return call(movements, 201, owner, "POST", {
            "operation_key": str(uuid4()), "component": r["id"], "quantity": quantity,
            "location": location, "operation": "receipt", "reason": "验收期初",
        })

    receipt()
    source = [
        {"line": 1, "description": "R-017", "quantity": 20, "location": a3},
        {"line": 2, "description": "R-017", "quantity": 5, "location": a3},
        {"line": 3, "description": "10 kΩ 0603", "quantity": 10, "location": a3},
        {"line": 4, "description": "六芯线束 Rev.B", "quantity": 3, "location": b2},
    ]
    drafts = path + "/intake-drafts/"
    named = call(drafts.rstrip("/"), 201, editor, "POST", {"title": "验收草稿"})
    named_path = drafts + named["id"]
    assert call(named_path, token=reader)["rows"] == []
    rename = {"version": named["version"], "title": "第二批来料"}
    call(named_path, 403, reader, "PATCH", rename)
    call(named_path, 200, editor, "PATCH", rename)
    call(named_path, 409, editor, "PATCH", rename)
    revision, changed_at = warehouse_clock(reader)
    assert revision > initial_revision and changed_at >= initial_time > 0
    assert next(d for d in call(drafts.rstrip("/"), token=reader) if d["id"] == named["id"])["title"] == "第二批来料"

    def save(rows, version=0, endpoint=None, token=owner, expected=200):
        return call(endpoint or drafts + str(uuid4()), expected, token, "POST", {"version": version, "rows": rows})

    def confirmation(saved):
        return {"operation_key": str(uuid4()), "version": saved["draft"]["version"],
                "snapshot": saved["preview"]["snapshot"]}

    cancelled = save(source)
    call(drafts + cancelled["draft"]["id"] + "/cancel", token=owner, method="POST", body={"version": 1})
    assert call(balance, token=reader)[0]["quantity"] == 12
    save(source, token=reader, expected=403)

    saved = save(source)
    endpoint = drafts + saved["draft"]["id"]
    preview = saved["preview"]
    assert preview["groups"][0]["allocations"][0]["after"] == 37 and preview["total"] == 25
    assert [row["status"] for row in preview["lines"]] == ["ready", "ready", "choose", "suspected"]
    assert call(balance, token=reader)[0]["quantity"] == 12
    call(foreign + "/intake-drafts/" + saved["draft"]["id"], 404, owner)

    source[1]["location"] = b2
    source[3]["new_part"] = {"name": "六芯线束 Rev.B", "sku": "WIRE-B", "kind": "custom", "drawing": "Rev.B"}
    split = save(source, 1, endpoint)
    assert [item["quantity"] for item in split["preview"]["groups"][0]["allocations"]] == [20, 5]
    assert split["preview"]["total"] == 28 and not search("WIRE-B")
    source[1]["location"] = a3
    joined = save(source, 2, endpoint)
    receipt_body = confirmation(joined)
    peer_call(endpoint + "/confirm", 403, reader, "POST", receipt_body)

    def confirm(token):
        payload = receipt_body if token == owner else {**receipt_body, "operation_key": str(uuid4())}
        try:
            submit = call if token == owner else peer_call
            return submit(endpoint + "/confirm", token=token, method="POST", body=payload), payload
        except AssertionError as error:
            assert error.args[0][2] == 409
            return None, payload

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(confirm, (owner, editor)))
    assert sum(response is not None for response, _ in results) == 1
    response, winning_payload = next((response, payload) for response, payload in results if response)
    assert call(endpoint + "/confirm", token=owner, method="POST", body=winning_payload) == response
    assert peer_call(balance, token=reader)[0]["quantity"] == call(balance, token=owner)[0]["quantity"] == 37
    assert search("WIRE-B")[0]["quantity"] == 3
    assert response["total"] == 28 and set(response["draft"]["completed"]) == {"1", "2", "4"}
    ledger = peer_call(movements, token=editor)["items"]
    assert sorted(entry["delta"] for entry in ledger if entry["reference"] == response["receipt"]) == [3, 25]

    resumed = peer_call(endpoint, token=editor)
    if restart:
        restart()
        assert peer_call(named_path, token=reader)["title"] == "第二批来料"
        assert peer_call(endpoint, token=editor) == resumed
        assert peer_call(balance, token=reader)[0]["quantity"] == 37
        assert peer_call(movements, token=editor)["items"] == ledger
        assert call(endpoint + "/confirm", token=owner, method="POST", body=winning_payload) == response
        assert peer_call(balance, token=reader)[0]["quantity"] == 37
        print("Service restart preserved the pending draft, balance, ledger and receipt replay")
    source[2]["component"] = r5["id"]
    saved = save(source, resumed["version"], endpoint, editor)
    second = call(endpoint + "/confirm", token=editor, method="POST", body=confirmation(saved))
    assert second["total"] == 10 and second["draft"]["state"] == "closed"
    assert search("R-018")[0]["quantity"] == 10

    quick = save([{**source[0], "quantity": 5}])
    quick_path = drafts + quick["draft"]["id"]
    receipt(1)
    call(quick_path + "/confirm", 409, owner, "POST", confirmation(quick))
    refreshed = save(quick["draft"]["rows"], quick["draft"]["version"], quick_path)
    assert refreshed["preview"]["groups"][0]["allocations"][0]["before"] == 38
    call(quick_path + "/confirm", token=owner, method="POST", body=confirmation(refreshed))
    assert call(balance, token=reader)[0]["quantity"] == 43

    incomplete = save([{**source[0], "location": outside}, {"line": 2, "description": "R-017",
                       "raw_quantity": "2 包", "location": a3}, {"line": 3, "description": "R-018",
                       "catalog_url": "https://item.szlcsc.com/99429.html", "location": b2, "quantity": 2,
                       "new_part": {"name": "重复来料", "sku": "R-018"}}])
    assert incomplete["preview"]["total"] == 0
    assert all(line["message"] for line in incomplete["preview"]["lines"])
    incoming = save([{"line": 1, "description": "新贴片", "location": b2, "quantity": 2,
                      "new_part": {"name": "新贴片", "catalog_code": "C888"}}])
    part("并发建档", "PRIOR", catalog_code="C888")
    call(drafts + incoming["draft"]["id"] + "/confirm", 409, owner, "POST", confirmation(incoming))
    assert search("C888")[0]["quantity"] == 0
    print("Intake acceptance passed: two confirmations 28 + 10, 12 → 37, replay, concurrent editor, search and stale balance")


if __name__ == "__main__":
    main()
