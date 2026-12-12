"""Run against a local service using an isolated database."""

import json
import secrets
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen

BASE_URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8765"


def call(path, expected=200, token=None, method="GET", body=None, *, base_url=BASE_URL):
    headers = {"Origin": "https://inventory.localhost"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if body is not None:
        headers["Content-Type"] = "application/json"
    request = Request(base_url + "/api" + path, headers=headers, method=method,
                      data=None if body is None else json.dumps(body).encode())
    try:
        response = urlopen(request, timeout=10)
    except HTTPError as error:
        response = error
    with response:
        assert response.status == expected, (path, expected, response.status, response.read())
        assert response.headers["Access-Control-Allow-Origin"] == "https://inventory.localhost"
        return json.load(response) if expected != 204 else None


def register():
    credentials = {"username": "test_" + secrets.token_hex(6), "password": secrets.token_urlsafe(24)}
    call("/accounts", 201, method="POST", body=credentials)
    return call("/sessions", method="POST", body=credentials)


def add_member(path, owner, user, editor=False):
    invitation = call(path + "/invites", 201, owner, "POST", {"role": "reader"})
    joined = call("/invites/join", 200, user["token"], "POST", {"code": invitation["code"]})
    assert joined["role"] == "reader"
    if editor:
        member = next(m for m in call(path + "/members", token=owner) if m["username"] == user["username"])
        call(f"{path}/members/{member['id']}", 200, owner, "PATCH", {"role": "editor"})


def main():
    owner = register()["token"]
    reader = register()["token"]
    other = register()["token"]
    warehouse = call("/warehouses", 201, owner, "POST", {"name": "电子实验室"})
    personal = call("/warehouses", 201, reader, "POST", {"name": "个人仓库"})
    path = f"/warehouses/{warehouse['id']}"
    call(path, 404, reader)
    call(f"/warehouses/{personal['id']}", 404, owner)
    invite = call(path + "/invites", 201, owner, "POST", {"role": "reader", "hours": 1})
    body = {"code": invite["code"]}
    assert call("/invites/preview", 200, reader, "POST", body)["name"] == "电子实验室"
    assert len(body["code"]) == 6 and body["code"].isdigit()
    assert call("/invites/join", 200, reader, "POST", body)["role"] == "reader"
    assert len(call("/warehouses", 200, reader)) == 2
    assert len(call(path + "/members", 200, owner)) == 2
    call(path + "/invites", 403, reader, "POST", {"role": "editor"})
    call(path + "/membership", 409, owner, "DELETE")
    call(path + "/invites/" + invite["code"], 204, owner, "DELETE")
    call("/invites/join", 404, other, "POST", body)
    call(path + "/membership", 204, reader, "DELETE")
    call(path, 404, reader)
    invite = call(path + "/invites", 201, owner, "POST", {"role": "editor"})
    call("/invites/join", 200, reader, "POST", {"code": invite["code"]})
    member = next(m for m in call(path + "/members", 200, owner) if m["role"] == "reader")
    member_path = f"{path}/members/{member['id']}"
    assert call(member_path, 200, owner, "PATCH", {"role": "editor", "manager": True})["manager"]
    call(path + "/members", 200, reader)
    call(member_path, 200, owner, "PATCH", {"role": "reader"})
    assert call(path, 200, reader)["role"] == "reader"
    call(member_path, 204, owner, "DELETE")
    call(path, 404, reader)
    invite = call(path + "/invites", 201, owner, "POST", {"role": "reader"})
    call("/invites/join", 200, reader, "POST", {"code": invite["code"]})
    block = f"{path}/blacklist/{member['id']}"
    call(block, 204, owner, "POST")
    call(path, 404, reader)
    invite = call(path + "/invites", 201, owner, "POST", {"role": "reader"})
    call("/invites/join", 403, reader, "POST", {"code": invite["code"]})
    call(block, 204, owner, "DELETE")
    call("/invites/join", 200, reader, "POST", {"code": invite["code"]})
    call(f"{path}/transfer/{member['id']}", 200, owner, "POST")
    assert call(path, 200, reader)["role"] == "owner"
    call(path + "/membership", 204, owner, "DELETE")
    call(path, 404, owner)
    call("/session", 204, reader, "DELETE")
    call(path, 401, reader)
    print("Warehouse HTTP smoke test passed")


if __name__ == "__main__":
    main()
