import http.client
import ipaddress
import json
import re
import socket
from email.utils import parsedate_to_datetime
from hashlib import sha1
from threading import Timer
from time import monotonic
from urllib.parse import urlsplit
from uuid import uuid4

TIMEOUT = 30
MAX_RESPONSE = 256 * 1024
BOX_ID = re.compile(r"[A-Za-z0-9_-]+")


class ExportError(Exception):
    def __init__(self, message, *, retry=False, retry_after=None):
        super().__init__(message)
        self.retry = retry
        self.retry_after = retry_after


def gateway_address(value):
    try:
        if not re.fullmatch(r"http://(?:[A-Za-z0-9.-]+|\[[0-9A-Fa-f:]+\])(?::[0-9]+)?"
                            r"(?:/[A-Za-z0-9_-]+)*/?", value):
            raise ValueError
        address = urlsplit(value.rstrip("/"))
        if address.hostname == "sprite.internal":
            if address.port is not None or not address.path.startswith("/v1/gateway/box/"):
                raise ValueError
        elif not ipaddress.ip_address(address.hostname).is_loopback:
            raise ValueError
        if address.port == 0:
            raise ValueError
        return address
    except ValueError:
        raise ValueError("Invalid Box gateway address") from None


def retry_delay(header, now):
    if not header:
        return 0
    if re.fullmatch(r"[0-9]+", header):
        return int(header.lstrip("0")[:6] or "0")
    try:
        return parsedate_to_datetime(header).timestamp() - now
    except (ValueError, OverflowError, OSError):
        return 0


def json_bytes(value):
    return (json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n").encode()


def conflict_item(body, name, kind):
    context = body.get("context_info")
    if body.get("code") != "item_name_in_use" or not isinstance(context, dict):
        return None
    items = context.get("conflicts")
    if isinstance(items, dict):
        items = [items]
    if not isinstance(items, list):
        return None
    for item in items:
        if (isinstance(item, dict) and item.get("type") == kind
                and item.get("name", name) == name and isinstance(item.get("id"), str)
                and BOX_ID.fullmatch(item["id"])):
            return item
    return None


def close_request(sock):
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


class BoxClient:
    def __init__(self, gateway, upload_gateway=None, parent_id="0"):
        self.gateway = gateway_address(gateway)
        # The Sprites gateway's mapping for Box's separate upload host still needs verification.
        self.upload_gateway = gateway_address(upload_gateway) if upload_gateway else self.gateway
        if not BOX_ID.fullmatch(parent_id):
            raise ValueError("Invalid Box parent folder ID")
        self.parent_id = parent_id

    @staticmethod
    def request(address, method, path, body=None, content_type=None, *, allow_conflict=False):
        deadline = monotonic() + TIMEOUT
        connection = http.client.HTTPConnection(address.hostname, address.port, timeout=TIMEOUT)
        timer = None
        try:
            connection.connect()
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise TimeoutError
            # A socket timeout alone can be extended by a slowly streaming response.
            timer = Timer(remaining, close_request, args=(connection.sock,))
            timer.daemon = True
            timer.start()
            headers = {"Content-Type": content_type} if content_type else {}
            connection.request(method, address.path + path, body=body, headers=headers)
            with connection.getresponse() as response:
                status = response.status
                if status == 429 or 500 <= status < 600:
                    raise ExportError(f"Box returned HTTP {status}", retry=True,
                                      retry_after=response.getheader("Retry-After"))
                if not (200 <= status < 300 or status == 409 and allow_conflict):
                    raise ExportError(f"Box returned HTTP {status}")
                raw = response.read(MAX_RESPONSE + 1)
        except (OSError, http.client.HTTPException) as exc:
            raise ExportError("Box network request failed", retry=True) from exc
        finally:
            if timer is not None:
                timer.cancel()
            connection.close()
        if len(raw) <= MAX_RESPONSE:
            try:
                data = json.loads(raw)
                if isinstance(data, dict):
                    return status, data
            except (ValueError, RecursionError):
                pass
        raise ExportError("Box returned an invalid response", retry=200 <= status < 300)

    def create_folder(self, name):
        payload = json_bytes({"name": name, "parent": {"id": self.parent_id}})
        status, body = self.request(self.gateway, "POST", "/2.0/folders", payload, "application/json",
                                    allow_conflict=True)
        if status == 409:
            item = conflict_item(body, name, "folder")
            if item:
                return item["id"]
            raise ExportError("Box folder name conflict has no matching folder")
        folder_id = body.get("id")
        if not isinstance(folder_id, str) or not BOX_ID.fullmatch(folder_id):
            raise ExportError("Box returned no valid folder ID", retry=True)
        return folder_id

    def rename_folder(self, folder_id, name):
        status, body = self.request(self.gateway, "PUT", f"/2.0/folders/{folder_id}", json_bytes({"name": name}),
                                    "application/json", allow_conflict=True)
        if status == 409:
            raise ExportError("Another Box folder already has this fight's name")
        if body.get("name") != name:
            raise ExportError("Box did not confirm the folder name", retry=True)

    def upload(self, folder_id, name, data, *, before_lookup):
        boundary = uuid4().hex
        attributes = json_bytes({"name": name, "parent": {"id": folder_id}})
        body = (
            f'--{boundary}\r\nContent-Disposition: form-data; name="attributes"\r\n'
            'Content-Type: application/json\r\n\r\n'
        ).encode() + attributes + (
            f'\r\n--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
            'Content-Type: application/octet-stream\r\n\r\n'
        ).encode() + data + f"\r\n--{boundary}--\r\n".encode()
        status, response = self.request(
            self.upload_gateway, "POST", "/api/2.0/files/content", body,
            f"multipart/form-data; boundary={boundary}", allow_conflict=True,
        )
        if status != 409:
            entries = response.get("entries")
            if (isinstance(entries, list) and len(entries) == 1 and isinstance(entries[0], dict)
                    and entries[0].get("type") == "file" and entries[0].get("name") == name):
                return
            raise ExportError("Box did not confirm the upload", retry=True)
        item = conflict_item(response, name, "file")
        if item:
            if not item.get("sha1"):
                before_lookup()
                _, item = self.request(self.gateway, "GET", f'/2.0/files/{item["id"]}?fields=sha1')
            if item.get("sha1") == sha1(data).hexdigest():
                return
        raise ExportError(f"Box file conflict for {name}: could not verify matching content")

    def list_items(self, folder_id):
        if not BOX_ID.fullmatch(folder_id):
            raise ValueError("Invalid Box folder ID")
        items, offset = [], 0
        while True:
            path = f"/2.0/folders/{folder_id}/items?fields=name,size,sha1"
            if offset:
                path += f"&offset={offset}"
            _, body = self.request(self.gateway, "GET", path)
            entries, total, limit = body.get("entries"), body.get("total_count"), body.get("limit")
            if (not isinstance(entries, list) or not all(isinstance(item, dict) for item in entries)
                    or type(total) is not int or total < 0 or type(limit) is not int or limit <= 0):
                raise ExportError("Box returned an invalid folder listing")
            items.extend(entries)
            offset += limit
            if offset >= total:
                return items
