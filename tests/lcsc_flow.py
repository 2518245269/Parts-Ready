"""Copied LCSC metadata, duplicate matching and an atomic new receipt."""

from uuid import uuid4

from warehouse_smoke import call, register


def main():
    owner = register()["token"]
    warehouse = call("/warehouses", 201, owner, "POST", {"name": "立创验收"})
    path = f"/warehouses/{warehouse['id']}"
    url = "https://www.lcsc.com/product-detail/C124375.html"
    location = call(path + "/locations", 201, owner, "POST", {"name": "A3"})["id"]
    product = {
        "name": "1x2P 间距:2.54mm 方针 直插", "model": "B-2100S02P-A110",
        "manufacturer": "Ckmtw(灿科盟)", "footprint": "插件,P=2.54mm", "raw": "名称：1x2P 间距:2.54mm 方针 直插",
    }
    source = {"line": 1, "description": product["name"], "catalog_code": "C124375",
              "catalog_url": url, "product": product, "location": location, "quantity": 6}

    def preview(row, endpoint=None, version=0):
        route = endpoint or path + "/intake-drafts/" + str(uuid4())
        return route, call(route, 200, owner, "POST", {"version": version, "rows": [row]})

    endpoint, initial = preview(source)
    assert initial["preview"]["lines"][0]["status"] == "suspected"
    assert initial["preview"]["total"] == 0
    assert call(path + "/components", token=owner)["items"] == []
    market_entry = str(uuid4())
    retry_entry = str(uuid4())
    _, new = preview({**source, "market_entry": market_entry,
                      "new_part": {key: product[key] for key in ("name", "model", "manufacturer", "footprint")}},
                     endpoint, 1)
    assert new["preview"]["lines"][0]["status"] == "ready_new"
    status = path + "/intake-drafts/market-status"
    assert call(status, 200, owner, "POST", {"entries": [market_entry, retry_entry]}) == []
    call(endpoint + "/confirm", 200, owner, "POST", {
        "version": new["draft"]["version"], "snapshot": new["preview"]["snapshot"], "operation_key": str(uuid4()),
    })
    assert call(status, 200, owner, "POST", {"entries": [market_entry, retry_entry]}) == [market_entry]
    parts = call(path + "/components?q=C124375", token=owner)["items"]
    assert len(parts) == 1 and parts[0]["quantity"] == 6 and parts[0]["catalog_url"] == url
    assert parts[0]["model"] == product["model"] and parts[0]["footprint"] == product["footprint"]
    _, existing = preview({**source, "product": {**product, "footprint": "Through Hole,P=2.54mm", "manufacturer": "Ckmtw"}})
    assert existing["preview"]["lines"][0]["selected"] == parts[0]["id"]
    assert existing["preview"]["groups"][0]["allocations"][0]["after"] == 12
    _, duplicate = preview({**source, "market_entry": market_entry})
    assert duplicate["preview"]["total"] == 0 and duplicate["preview"]["lines"][0]["status"] == "deferred"
    _, conflict = preview({**source, "component": parts[0]["id"], "product": {**product, "model": "B-2100S03P-A110"}})
    assert conflict["preview"]["total"] == 0 and conflict["preview"]["lines"][0]["status"] == "choose"
    print("LCSC intake passed: C124375, 6 existing + 6 preview, and conflicting model blocked")


if __name__ == "__main__":
    main()
