"""Verify the inventory contract against a local service with an isolated database."""

from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from warehouse_smoke import call, register


def main():
    owner, editor, reader = (register() for _ in range(3))
    owner_token, editor_token, reader_token = (user["token"] for user in (owner, editor, reader))
    warehouse = call("/warehouses", 201, owner_token, "POST", {"name": "库存测试仓"})
    other = call("/warehouses", 201, owner_token, "POST", {"name": "另一仓"})
    path = f"/warehouses/{warehouse['id']}"
    other_path = f"/warehouses/{other['id']}"
    for token, role in ((editor_token, "editor"), (reader_token, "reader")):
        invite = call(path + "/invites", 201, owner_token, "POST", {"role": role})
        call("/invites/join", 200, token, "POST", {"code": invite["code"]})

    location = call(path + "/locations", 201, owner_token, "POST", {"name": "A柜-03抽-02格"})
    second = call(path + "/locations", 201, editor_token, "POST", {"name": "B格"})
    foreign = call(other_path + "/locations", 201, owner_token, "POST", {"name": "A柜-03抽-02格"})
    call(path + "/locations", 409, owner_token, "POST", {"name": location["name"]})
    call(path + "/locations", 403, reader_token, "POST", {"name": "只读禁止"})
    standard = {"name": "10 kΩ 电阻", "sku": "R-10K", "catalog_code": "c25804", "specs": "10 kΩ"}
    part = call(path + "/components", 201, owner_token, "POST", standard)
    assert part["quantity"] == 0 and part["catalog_code"] == "C25804"
    call(path + "/components", 409, editor_token, "POST", {**standard, "sku": "R-OTHER"})
    call(other_path + "/components", 201, owner_token, "POST", standard)
    call(path + "/components", 403, reader_token, "POST", {"name": "只读禁止"})
    custom = call(path + "/components", 201, editor_token, "POST",
                  {"name": "线束", "kind": "custom", "drawing": "D1 v2", "supplier": "本地定制"})
    assert custom["catalog_code"] is None and custom["sku"]
    assert call(path + "/components?q=c25804", token=reader_token)["items"][0]["id"] == part["id"]
    balances = f"{path}/components/{part['id']}/balances"
    ledger = f"{path}/stock-movements"
    assert call(balances, token=reader_token) == []

    def payload(operation, quantity, location_id=location["id"]):
        return {"component": part["id"], "location": location_id, "operation": operation,
                "quantity": quantity, "reason": "仓库验收", "reference": "TEST",
                "operation_key": str(uuid4())}

    intake = payload("receipt", 30)
    receipt = call(ledger, 201, owner_token, "POST", intake)
    assert call(ledger, 201, owner_token, "POST", intake) == receipt
    call(ledger, 409, owner_token, "POST", {**intake, "quantity": 31})
    call(ledger, 403, reader_token, "POST", payload("issue", 1))
    call(ledger, 404, owner_token, "POST", payload("receipt", 1, foreign["id"]))
    call(ledger, 422, editor_token, "POST", payload("receipt", 1.5))
    call(ledger, 409, editor_token, "POST", payload("issue", 31))
    issue = call(ledger, 201, editor_token, "POST", payload("issue", 8))
    assert issue["balance"] == 22
    call(ledger, 201, editor_token, "POST", payload("receipt", 3, second["id"]))
    rows = call(ledger, token=reader_token)["items"]
    assert [(row["delta"], row["balance"], row["username"]) for row in rows] == [
        (3, 3, editor["username"]), (-8, 22, editor["username"]), (30, 30, owner["username"])
    ]
    assert rows[1]["location_name"] == location["name"] and rows[1]["reference"] == "TEST"

    def concurrent_issue(token):
        try:
            call(ledger, 201, token, "POST", payload("issue", 20))
        except AssertionError as error:
            assert error.args[0][2] == 409
            return False
        return True

    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(concurrent_issue, (editor_token, owner_token))) == 1
    assert {row["id"]: row["quantity"] for row in call(balances, token=reader_token)} == {
        location["id"]: 2, second["id"]: 3,
    }
    assert call(path + "/components?q=R-10K", token=reader_token)["items"][0]["quantity"] == 5
    assert call(other_path + "/components?q=R-10K", token=owner_token)["items"][0]["quantity"] == 0
    assert len(call(ledger, token=reader_token)["items"]) == 4
    print("Inventory HTTP smoke test passed")


if __name__ == "__main__":
    main()
