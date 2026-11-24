# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Arte e Informatica di Loris Modena e C. s.a.s.
"""Portable PrestaShop legacy Webservice client with scoped product updates."""

import argparse
import hashlib
from decimal import Decimal
from datetime import datetime
import struct
import zlib
import base64
import json
import os
import re
import ssl
import sys
import tempfile
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import (
    HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener,
)
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "local" / "shops.json"
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
ALIAS = re.compile(r"[a-z][a-z0-9-]{0,63}\Z")
FIELD = re.compile(r"[a-z][a-z0-9_]{0,63}\Z")
KEY = re.compile(r"[A-Za-z0-9]{32}\Z")


class ClientError(Exception):
    """An error whose message can be displayed without exposing input values."""


def require(condition, message):
    if not condition:
        raise ClientError(message)


def unique_object(pairs):
    result = {}
    for name, value in pairs:
        require(name not in result, "Duplicate configuration field.")
        result[name] = value
    return result


def fields(value, required, optional=()):
    require(isinstance(value, dict), "Expected a configuration object.")
    require(set(required) <= set(value) <= set(required) | set(optional),
            "Missing or unsupported configuration fields.")


def valid_url(value):
    require(isinstance(value, str) and 1 <= len(value) <= 2048,
            "Invalid shop URL.")
    require(re.fullmatch(r"https://[A-Za-z0-9.:-]+(?:/[A-Za-z0-9_/-]*)?", value)
            is not None, "Shop URL must be a plain HTTPS installation root.")
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        raise ClientError("Invalid shop URL.") from None
    require(bool(parsed.hostname) and (port is None or 1 <= port <= 65535),
            "Invalid shop URL host or port.")
    require(not any(part in {".", ".."} for part in parsed.path.split("/")),
            "Invalid shop installation path.")
    require(not parsed.path.rstrip("/").endswith("/api"),
            "Use the installation root, without /api/.")
    return value.rstrip("/") + "/"


def load_config(path=CONFIG):
    try:
        with path.open("rb") as handle:
            raw = handle.read(128 * 1024 + 1)
        require(len(raw) <= 128 * 1024, "Configuration exceeds the size limit.")
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
    except (OSError, UnicodeError, ValueError):
        raise ClientError("Cannot read configuration. Run init and edit local/shops.json privately.") from None
    fields(data, ("schema_version", "sites"))
    require(type(data["schema_version"]) is int and data["schema_version"] == 1,
            "Unsupported configuration schema version.")
    require(isinstance(data["sites"], dict) and 1 <= len(data["sites"]) <= 100,
            "Configure between 1 and 100 sites.")
    for alias, site in data["sites"].items():
        require(ALIAS.fullmatch(alias) is not None, "Invalid site alias.")
        fields(site, ("base_url", "api_type", "prestashop_version", "environment",
                      "shop_id", "credentials"))
        valid_url(site["base_url"])
        require(site["api_type"] == "webservice",
                "Unsupported API type. Only legacy webservice is implemented.")
        require(isinstance(site["prestashop_version"], str)
                and re.fullmatch(r"(?:1\.7|8|9)(?:\.[0-9]{1,3}){0,2}",
                                 site["prestashop_version"]) is not None,
                "Invalid supported PrestaShop version label.")
        require(isinstance(site["environment"], str)
                and site["environment"] in {"development", "staging", "production"},
                "Invalid environment.")
        shop_id = site["shop_id"]
        require(shop_id is None or (type(shop_id) is int and 1 <= shop_id <= 2147483647),
                "Invalid internal shop ID.")
        credentials = site["credentials"]
        require(isinstance(credentials, dict) and 1 <= len(credentials) <= 20,
                "Configure between 1 and 20 credential profiles per site.")
        for profile, credential in credentials.items():
            require(ALIAS.fullmatch(profile) is not None, "Invalid credential alias.")
            fields(credential, ("api_key",))
            key = credential["api_key"]
            require(isinstance(key, str) and (key == "REPLACE_LOCALLY" or KEY.fullmatch(key)),
                    "Legacy keys must contain exactly 32 ASCII letters and digits.")
    return data


def initialize():
    CONFIG.parent.mkdir(mode=0o700, exist_ok=True)
    try:
        with CONFIG.open("xb") as handle:
            CONFIG.chmod(0o600)
            handle.write((ROOT / "config" / "shops.example.json").read_bytes())
    except FileExistsError:
        raise ClientError("Local configuration already exists; it was not overwritten.") from None
    print("Created local/shops.json with placeholders. Edit it privately before connecting.")


class NoRedirect(HTTPRedirectHandler):
    """Never forward authenticated requests through redirects."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class LegacyWebserviceClient:
    """HTTPS adapter with reads, scoped product edits and product image uploads."""

    def __init__(self, site, credential):
        self.preview = False
        self.endpoint = valid_url(site["base_url"]) + "api/"
        self.shop_id = site["shop_id"]
        self.key = credential["api_key"]
        require(KEY.fullmatch(self.key) is not None, "Replace the local key placeholder before connecting.")
        self.authorization = "Basic " + base64.b64encode(
            (self.key + ":").encode("ascii")).decode("ascii")
        self.opener = build_opener(
            ProxyHandler({}), HTTPSHandler(context=ssl.create_default_context()), NoRedirect())

    def get(self, resource="", record_id=None, params=None):
        return self._request("GET", resource, record_id, params)

    def _request(self, method, resource="", record_id=None, params=None, body=None, image_product_id=None, content_type=None):
        require(method == "GET" or not self.preview, "Preview permits only GET requests.")
        require(method in {"GET", "PUT", "POST", "PATCH"}, "Unsupported HTTP method.")
        require(method not in {"PUT", "PATCH"} or (resource in ({"products", "stock_availables"} | set(CATALOG_ENTITIES)) and record_id is not None
                and isinstance(body, bytes) and len(body) <= MAX_RESPONSE_BYTES),
                "Only bounded product or stock XML updates are supported.")
        require(image_product_id is None or (resource == "images" and record_id is None
                and type(image_product_id) is int and 1 <= image_product_id <= 2147483647),
                "Invalid product image route.")
        xml_create = (resource in ({"products", "manufacturers", "specific_prices"} | set(CATALOG_ENTITIES)) and record_id is None
                      and image_product_id is None and content_type is None
                      and isinstance(body, bytes) and len(body) <= MAX_RESPONSE_BYTES)
        image_create = (resource == "images" and image_product_id is not None and isinstance(body, bytes)
                        and len(body) <= MAX_IMAGE_BYTES + 1024 and isinstance(content_type, str)
                        and re.fullmatch(r"multipart/form-data; boundary=[a-f0-9]{48}", content_type))
        require(method != "POST" or xml_create or image_create,
                "Only bounded catalog record creation or image uploads are supported.")
        require(content_type is None or method == "POST", "Unsupported content type override.")
        require(isinstance(resource, str) and (resource == "" or FIELD.fullmatch(resource)),
                "Invalid resource name.")
        require(record_id is None or (type(record_id) is int and 1 <= record_id <= 2147483647),
                "Invalid record ID.")
        require(resource != "" or record_id is None, "A record ID requires a resource.")
        url = self.endpoint + resource
        if image_product_id is not None:
            url += "/products/" + str(image_product_id)
        if record_id is not None:
            url += "/" + str(record_id)
        query = dict(params or {})
        if self.shop_id is not None and resource:
            query["id_shop"] = str(self.shop_id)
        if query:
            url += "?" + urlencode(query)
        headers = {"Authorization": self.authorization,
                   "Accept": "application/xml, application/json",
                   "User-Agent": "PrestaShop-AI-Toolkit/initial"}
        if body is not None:
            headers["Content-Type"] = content_type or "application/xml; charset=utf-8"
        request = Request(url, headers=headers, method=method, data=body)
        try:
            with self.opener.open(request, timeout=30) as response:
                raw = response.read(MAX_RESPONSE_BYTES + 1)
        except HTTPError as error:
            status = error.code
            error.close()
            raise ClientError("Webservice request failed (HTTP {}). Response omitted.".format(status)) from None
        except (URLError, OSError, ValueError):
            raise ClientError("Webservice connection failed. Check endpoint, TLS and network access.") from None
        require(len(raw) <= MAX_RESPONSE_BYTES, "Response exceeds the 2 MiB limit; narrow the request.")
        try:
            result = raw.decode("utf-8")
        except UnicodeError:
            raise ClientError("Expected a UTF-8 text response.") from None
        for secret in (self.authorization, self.authorization[6:], self.key):
            result = result.replace(secret, "[REDACTED]")
        require(not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", result),
                "Response contains unsupported control characters.")
        return result

    def upload_product_image(self, record_id, image_path, site_alias):
        """Append one PNG image; preserve existing images and product fields."""
        require(type(record_id) is int and 1 <= record_id <= 2147483647, "Invalid record ID.")
        require(isinstance(site_alias, str) and ALIAS.fullmatch(site_alias), "Invalid site alias.")
        require(self.shop_id is not None, "Image uploads require an explicit internal shop ID.")
        path = Path(image_path)
        require(path.is_file() and not path.is_symlink(), "Expected a regular local PNG file.")
        with path.open("rb") as handle:
            image = handle.read(MAX_IMAGE_BYTES + 1)
        width, height = validate_png(image)
        root = parse_xml(self.get())
        rights = root.find("api/images")
        products = root.find("api/products")
        require(rights is not None and rights.get("get") == "true" and rights.get("post") == "true"
                and products is not None and products.get("get") == "true",
                "Product/image access is unavailable.")
        types = parse_xml(self.get("images")).find("image_types/products")
        require(types is not None and "image/png" in {mime.strip() for mime in types.get("upload_allowed_mimetypes", "").split(",")},
                "Target does not advertise PNG uploads.")
        before = self.get("products", record_id)
        product = parse_xml(before).find("product")
        require(product is not None and product.findtext("id") == str(record_id), "Unexpected product response.")
        original_state = product_state(product)
        original_images = product_image_ids(product)
        directory = ROOT / "local" / "changes"
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        snapshot = Path(tempfile.mkdtemp(prefix=site_alias + "-product-" + str(record_id) + "-image-", dir=directory))
        save_private(snapshot / "before.xml", before.encode("utf-8"))
        save_private(snapshot / "source.png", image)
        save_private(snapshot / "plan.json", json.dumps({
            "site": site_alias, "shop_id": self.shop_id, "product_id": record_id,
            "operation": "append-image", "sha256": hashlib.sha256(image).hexdigest(),
            "width": width, "height": height, "previous_image_ids": original_images,
        }, indent=2).encode("utf-8"))
        latest = parse_xml(self.get("products", record_id)).find("product")
        require(latest is not None and product_state(latest) == original_state,
                "Product changed during preparation; upload cancelled.")
        boundary = os.urandom(24).hex()
        while boundary.encode("ascii") in image:
            boundary = os.urandom(24).hex()
        body = ("--" + boundary + '\r\nContent-Disposition: form-data; name="image"; '
                'filename="product-test.png"\r\nContent-Type: image/png\r\n\r\n').encode("ascii")
        body += image + ("\r\n--" + boundary + "--\r\n").encode("ascii")
        try:
            response = send_change(self, snapshot, "POST", "images", body=body, image_product_id=record_id,
                                     content_type="multipart/form-data; boundary=" + boundary)
            save_private(snapshot / "response.xml", response.encode("utf-8"))
            after = self.get("products", record_id)
            save_private(snapshot / "after.xml", after.encode("utf-8"))
            verified = parse_xml(after).find("product")
            require(verified is not None, "Missing product verification response.")
            current_images = product_image_ids(verified)
            added = [value for value in current_images if value not in original_images]
            require(len(added) == 1 and current_images == original_images + added,
                    "Image association verification failed.")
            image_id = added[0]
            listing = self._request("GET", "images", image_product_id=record_id)
            save_private(snapshot / "images-after.xml", listing.encode("utf-8"))
            listing_ids = [node.get("id") for node in parse_xml(listing).iter("declination")]
            require(str(image_id) in listing_ids, "Uploaded image is absent from the image resource.")
            self._verify_image_product(product, verified, image_id)
            save_private(snapshot / "result.json", json.dumps({"image_id": image_id}).encode("utf-8"))
            return image_id, snapshot
        except ClientError as error:
            raise ClientError("Upload or verification failed; the image may already exist. Inspect local snapshots "
                              "and the product before retrying. " + str(error)) from None

    def _verify_image_product(self, product, verified, image_id):
        """Ignore XML indentation while checking all unrelated product values."""
        nodes = verified.findall("associations/images/image")
        for node in nodes:
            if node.findtext("id") == str(image_id):
                verified.find("associations/images").remove(node)
        container = verified.find("associations/images")
        original_container = product.find("associations/images")
        container.text = original_container.text if original_container is not None else ""
        expected = product_state(product)
        actual = product_state(verified)
        for field in ("date_upd", "id_default_image"):
            expected.pop(field, None)
            actual.pop(field, None)
        require(actual == expected, "Unrelated product fields changed after upload.")
        old_cover = product.findtext("id_default_image") or ""
        expected_cover = old_cover if old_cover not in ("", "0") else str(image_id)
        require(verified.findtext("id_default_image") == expected_cover,
                "Unexpected cover change after upload.")

    def set_reference(self, record_id, reference, site_alias):
        """Update only the reference, preserving the full writable product state."""
        require(type(record_id) is int and 1 <= record_id <= 2147483647, "Invalid record ID.")
        require(isinstance(reference, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", reference),
                "Reference must contain 1-64 ASCII letters, digits, hyphens or underscores.")
        return self._update_product(record_id, {"reference": reference}, site_alias)

    def set_metadata(self, record_id, language_id, title, description, site_alias):
        """Update title and description only in one explicitly selected language."""
        require(type(language_id) is int and 1 <= language_id <= 2147483647,
                "Invalid language ID.")
        changes = {"meta_title": title, "meta_description": description}
        for field, value in changes.items():
            limit = 255 if field == "meta_title" else 512
            require(isinstance(value, str) and value.strip() == value and 1 <= len(value) <= limit
                    and not re.search(r"[<>={}\x00-\x1f\x7f]", value),
                    "Metadata must be nonempty plain text within the field limit.")
        return self._update_product(record_id, changes, site_alias, language_id)

    def _create_record(self, resource, element, fields, site_alias):
        """Create one allowlisted XML entity, preserving private request evidence."""
        require((resource, element) in {("manufacturers", "manufacturer"), ("specific_prices", "specific_price")},
                "Unsupported creation resource.")
        require(isinstance(site_alias, str) and ALIAS.fullmatch(site_alias) and self.shop_id is not None,
                "Creation requires a valid site alias and explicit shop scope.")
        rights = parse_xml(self.get()).find("api/" + resource)
        require(rights is not None and rights.get("get") == "true" and rights.get("post") == "true",
                "Resource read/create access is unavailable.")
        schema = parse_xml(self.get(resource, params={"schema": "synopsis"})).find(element)
        require(schema is not None, "Creation schema is unavailable.")
        for name, value in fields.items():
            field = schema.find(name)
            require(field is not None and not is_read_only(field), "Requested creation field is unsupported.")
            maximum = field.get("maxSize")
            require(maximum is None or (maximum.isdigit() and len(value) <= int(maximum)),
                    "Creation value exceeds the live schema limit.")
        require(all(field.tag in fields for field in schema if field.get("required") == "true"),
                "Target schema requires additional creation fields.")
        root = ElementTree.Element("prestashop")
        entity = ElementTree.SubElement(root, element)
        for name, value in fields.items():
            ElementTree.SubElement(entity, name).text = value
        payload = ElementTree.tostring(root, encoding="utf-8", xml_declaration=True)
        directory = ROOT / "local" / "changes"
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        snapshot = Path(tempfile.mkdtemp(prefix=site_alias + "-create-" + resource + "-", dir=directory))
        save_private(snapshot / "request.xml", payload)
        save_private(snapshot / "plan.json", json.dumps({
            "site": site_alias, "shop_id": self.shop_id, "operation": "create",
            "resource": resource, "fields": fields,
        }, indent=2).encode("utf-8"))
        try:
            response = send_change(self, snapshot, "POST", resource, body=payload)
            save_private(snapshot / "response.xml", response.encode("utf-8"))
            created = parse_xml(response).find(element)
            identifier = created.findtext("id") if created is not None else None
            require(identifier is not None and identifier.isdigit() and 1 <= int(identifier) <= 2147483647,
                    "Creation response contains no valid entity ID.")
            after = self.get(resource, int(identifier))
            save_private(snapshot / "after.xml", after.encode("utf-8"))
            verified = parse_xml(after).find(element)
            require(verified is not None and verified.findtext("id") == identifier
                    and creation_fields_match(verified, fields), "Created record verification failed.")
            return int(identifier), snapshot
        except ClientError as error:
            raise ClientError("Creation or verification failed. The record may already exist; inspect "
                              "local evidence before retrying. " + str(error)) from None

    def create_virtual_draft(self, site_alias, reference, texts, categories, brand_id, tax_group):
        return self.create_product_draft(site_alias, reference, texts, categories, brand_id, tax_group)

    def create_product_draft(self, site_alias, reference, texts, categories, brand_id, tax_group, physical=False):
        """Create an inactive, zero-priced product and verify the stored draft."""
        require(ALIAS.fullmatch(site_alias) and self.shop_id and isinstance(reference, str)
                and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", reference),
                "Invalid site, shop scope or module reference.")
        require(isinstance(categories, list) and categories and all(type(n) is int and n > 0 for n in categories)
                and len(categories) == len(set(categories)), "Invalid categories.")
        require(type(brand_id) is int and brand_id >= 0 and type(tax_group) is int and tax_group >= 0,
                "Invalid manufacturer or tax group.")
        require(isinstance(texts, dict) and set(texts) == {"name", "link_rewrite", "description_short", "description"}
                and all(isinstance(v, dict) and v for v in texts.values()), "Invalid translated fields.")
        rights = parse_xml(self.get()).find("api/products")
        require(rights is not None and all(rights.get(m) == "true" for m in ("get", "post")),
                "Product read and creation rights are required.")
        schema = parse_xml(self.get("products", params={"schema": "synopsis"})).find("product")
        values = {"reference": reference, "active": "0", "price": "0", "state": "1",
                  "type": "virtual", "is_virtual": "1", "product_type": "virtual",
                  "available_for_order": "0", "id_category_default": str(categories[0]),
                  "id_manufacturer": str(brand_id), "id_tax_rules_group": str(tax_group)}
        if physical:
            values.update(type="simple", is_virtual="0", product_type="standard")
            if schema is not None and schema.find("product_type") is None:
                del values["product_type"]
        require(schema is not None and all(schema.find(k) is not None for k in values)
                and all(f.tag in values or f.tag in texts for f in schema if f.get("required") == "true"),
                "Product schema is incompatible.")
        root = ElementTree.Element("prestashop")
        product = ElementTree.SubElement(root, "product")
        for key, value in values.items():
            ElementTree.SubElement(product, key).text = value
        require(set(texts) == {"name", "link_rewrite", "description_short", "description"}, "Invalid text fields.")
        for key, translations in texts.items():
            require(translations and translations.keys() == texts["name"].keys(), "Missing translation.")
            field = ElementTree.SubElement(product, key)
            for lang, value in translations.items():
                require(str(lang).isdigit() and int(lang) > 0 and isinstance(value, str) and value.strip()
                        and len(value) <= (128 if key in {"name", "link_rewrite"} else 800)
                        and not re.search(r"[<>\x00-\x1f]", value), "Invalid product text.")
                if key == "link_rewrite":
                    require(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", value), "Invalid product URL slug.")
                ElementTree.SubElement(field, "language", id=str(lang)).text = value
        group = ElementTree.SubElement(ElementTree.SubElement(product, "associations"), "categories")
        for category in categories:
            ElementTree.SubElement(ElementTree.SubElement(group, "category"), "id").text = str(category)
        matches = parse_xml(self.get("products", params={"filter[reference]": "[" + reference + "]",
                                                        "display": "[id,reference]", "limit": "2"}))
        require(matches.find("products") is not None and not list(matches.find("products")), "Reference already exists.")
        directory = ROOT / "local" / "changes"
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        snapshot = Path(tempfile.mkdtemp(prefix=site_alias + "-draft-", dir=directory))
        payload = ElementTree.tostring(root, encoding="utf-8", xml_declaration=True)
        save_private(snapshot / "request.xml", payload)
        response = send_change(self, snapshot, "POST", "products", body=payload)
        save_private(snapshot / "response.xml", response.encode())
        identifier = parse_xml(response).findtext("product/id", "")
        require(identifier.isdigit() and int(identifier) > 0, "Inspect creation response before retrying.")
        after = self.get("products", int(identifier))
        save_private(snapshot / "after.xml", after.encode())
        record = parse_xml(after).find("product")
        require(record is not None and record.findtext("id") == identifier, "Draft verification ID mismatch.")
        for key, value in values.items():
            actual = record.findtext(key)
            require((Decimal(actual) == 0 if key == "price" else actual == value),
                    "Draft verification failed for " + key)
        require({int(e.text) for e in record.findall("associations/categories/category/id")} == set(categories),
                "Category verification failed.")
        for key, translations in texts.items():
            require({e.get("id"): e.text for e in record.findall(key + "/language")} == translations,
                    "Translation verification failed for " + key)
        require(not record.findall("associations/images/image") and not record.findall("associations/attachments/attachment"),
                "Unexpected draft assets.")
        return int(identifier), snapshot

    def set_brand(self, product_id, name, site_alias):
        """Reuse or create a brand, then change only the product manufacturer ID."""
        require(type(product_id) is int and 1 <= product_id <= 2147483647, "Invalid product ID.")
        require(isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 .&_-]{0,63}", name)
                and name.strip() == name, "Brand name must be 1-64 supported ASCII characters.")
        require(isinstance(site_alias, str) and ALIAS.fullmatch(site_alias) and self.shop_id is not None,
                "Brand updates require explicit site and shop scope.")
        product_rights = parse_xml(self.get()).find("api/products")
        require(product_rights is not None and product_rights.get("get") == "true"
                and product_rights.get("put") == "true", "Product read/update access is unavailable.")
        product = parse_xml(self.get("products", product_id)).find("product")
        require(product is not None and product.findtext("id") == str(product_id), "Unexpected product response.")
        matches = parse_xml(self.get("manufacturers", params={
            "filter[name]": "[" + name + "]", "display": "full", "limit": "0,2",
        })).find("manufacturers")
        require(matches is not None and len(matches) <= 1, "Brand lookup is missing or ambiguous.")
        if len(matches):
            brand = matches[0]
            identifier = brand.findtext("id") or ""
            require(brand.findtext("name", "").casefold() == name.casefold()
                    and identifier.isdigit() and 1 <= int(identifier) <= 2147483647,
                    "Unexpected brand lookup response.")
            brand_id = int(identifier)
        else:
            brand_id, _ = self._create_record("manufacturers", "manufacturer", {"name": name, "active": "1"}, site_alias)
        snapshot = self._update_product(product_id, {"id_manufacturer": str(brand_id)}, site_alias)
        return brand_id, snapshot

    def create_discount(self, product_id, percent, start, end, site_alias):
        """Create a shop-specific percentage discount for all customer contexts."""
        require(type(product_id) is int and 1 <= product_id <= 2147483647, "Invalid product ID.")
        require(isinstance(percent, str) and re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{1,4})?", percent)
                and 0 < Decimal(percent) <= 100, "Discount must be greater than zero and at most 100 percent.")
        require(isinstance(site_alias, str) and ALIAS.fullmatch(site_alias) and self.shop_id is not None,
                "Discount creation requires explicit site and shop scope.")
        for timestamp in (start, end):
            require(isinstance(timestamp, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}", timestamp),
                    "Use a shop-local timestamp in YYYY-MM-DD HH:MM:SS format.")
            try:
                datetime.strptime(timestamp, "%Y-%m-%d %H:%M:%S")
            except ValueError:
                raise ClientError("Invalid discount calendar date.") from None
        require(start <= end, "Discount start must not follow its end.")
        product = parse_xml(self.get("products", product_id)).find("product")
        require(product is not None and product.findtext("id") == str(product_id), "Unexpected product response.")
        fields = {"id_shop_group": "0", "id_shop": str(self.shop_id), "id_cart": "0",
                  "id_product": str(product_id), "id_product_attribute": "0", "id_currency": "0",
                  "id_country": "0", "id_group": "0", "id_customer": "0", "id_specific_price_rule": "0",
                  "price": "-1.000000", "from_quantity": "1", "reduction": format(Decimal(percent) / 100, ".6f"),
                  "reduction_tax": "1", "reduction_type": "percentage", "from": start, "to": end}
        listing = parse_xml(self.get("specific_prices", params={
            "filter[id_product]": "[" + str(product_id) + "]", "display": "full", "limit": "0,101",
        })).find("specific_prices")
        require(listing is not None and len(listing) <= 100, "Discount list is incomplete or too large to check.")
        for row in listing:
            if creation_fields_match(row, fields):
                identifier = row.findtext("id") or ""
                require(identifier.isdigit() and 1 <= int(identifier) <= 2147483647, "Invalid existing discount ID.")
                return int(identifier), None
            row_shop = row.findtext("id_shop")
            row_from = row.findtext("from")
            row_to = row.findtext("to")
            require(row_shop is not None and row_from is not None and row_to is not None,
                    "Incomplete existing discount response.")
            if row_shop in ("0", str(self.shop_id)):
                require(not ((row_from == "0000-00-00 00:00:00" or row_from <= end)
                             and (row_to == "0000-00-00 00:00:00" or row_to >= start)),
                        "An overlapping product discount exists; resolve it before creating another.")
        return self._create_record("specific_prices", "specific_price", fields, site_alias)

    def add_stock(self, product_id, amount, site_alias, combination_id=0):
        """Add a positive quantity to one verified shop-specific stock row."""
        require(type(product_id) is int and 1 <= product_id <= 2147483647, "Invalid product ID.")
        require(type(combination_id) is int and 0 <= combination_id <= 2147483647, "Invalid combination ID.")
        require(type(amount) is int and 1 <= amount <= 2147483647, "Amount must be a positive integer.")
        require(isinstance(site_alias, str) and ALIAS.fullmatch(site_alias), "Invalid site alias.")
        require(self.shop_id is not None, "Stock changes require explicit shop scope.")
        api_root = parse_xml(self.get())
        rights = api_root.find("api/stock_availables")
        products = api_root.find("api/products")
        require(rights is not None and rights.get("get") == "true" and rights.get("put") == "true"
                and products is not None and products.get("get") == "true", "Product/stock access is unavailable.")
        schema = parse_xml(self.get("stock_availables", params={"schema": "synopsis"})).find("stock_available")
        require(schema is not None, "Stock schema is unavailable.")
        quantity_schema = schema.find("quantity")
        require(quantity_schema is not None and not is_read_only(quantity_schema)
                and quantity_schema.get("format") == "isInt", "Quantity is not a supported writable field.")
        product = parse_xml(self.get("products", product_id)).find("product")
        require(product is not None and product.findtext("id") == str(product_id), "Unexpected product response.")
        combinations = [node.findtext("id") for node in product.findall("associations/combinations/combination")]
        require((combination_id == 0 and not combinations) or str(combination_id) in combinations,
                "Select an existing combination explicitly for a combination product.")
        listing = parse_xml(self.get("stock_availables", params={
            "filter[id_product]": "[" + str(product_id) + "]",
            "filter[id_product_attribute]": "[" + str(combination_id) + "]",
            "display": "full", "limit": "0,2",
        })).find("stock_availables")
        require(listing is not None and len(listing) == 1 and listing[0].tag == "stock_available",
                "Stock row is missing or ambiguous; shared stock is not supported.")
        stock_id_text = listing[0].findtext("id")
        require(stock_id_text is not None and stock_id_text.isdigit()
                and 1 <= int(stock_id_text) <= 2147483647, "Invalid stock row ID.")
        stock_id = int(stock_id_text)
        before = self.get("stock_availables", stock_id)
        original = parse_xml(before)
        stock = original.find("stock_available")
        require(stock is not None and stock.findtext("id") == str(stock_id)
                and stock.findtext("id_product") == str(product_id)
                and stock.findtext("id_product_attribute") == str(combination_id)
                and stock.findtext("id_shop") == str(self.shop_id)
                and stock.findtext("id_shop_group") == "0" and stock.findtext("depends_on_stock") == "0",
                "Unexpected stock scope or managed stock; update cancelled.")
        require(len(stock.findall("quantity")) == 1, "Quantity field is missing or ambiguous.")
        current_text = stock.findtext("quantity") or ""
        require(re.fullmatch(r"-?[0-9]{1,10}", current_text), "Invalid existing quantity.")
        current = int(current_text)
        updated = current + amount
        require(-2147483648 <= current <= 2147483647 and -2147483648 <= updated <= 2147483647,
                "Quantity exceeds the supported integer range.")
        original_state = product_state(stock)
        stock.find("quantity").text = str(updated)
        expected = product_state(stock)
        writable = {field.tag for field in schema if not is_read_only(field)} | {"id"}
        for field in list(stock):
            if field.tag not in writable:
                stock.remove(field)
        for node in original.iter():
            node.attrib = {}
        payload = ElementTree.tostring(original, encoding="utf-8", xml_declaration=True)
        directory = ROOT / "local" / "changes"
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        snapshot = Path(tempfile.mkdtemp(prefix=site_alias + "-stock-" + str(stock_id) + "-", dir=directory))
        save_private(snapshot / "before.xml", before.encode("utf-8"))
        save_private(snapshot / "request.xml", payload)
        save_private(snapshot / "plan.json", json.dumps({
            "site": site_alias, "shop_id": self.shop_id, "product_id": product_id,
            "combination_id": combination_id, "stock_id": stock_id,
            "operation": "add-stock", "amount": amount, "before": current, "after": updated,
        }, indent=2).encode("utf-8"))
        latest = parse_xml(self.get("stock_availables", stock_id)).find("stock_available")
        require(latest is not None and product_state(latest) == original_state,
                "Stock changed during preparation; update cancelled.")
        try:
            send_change(self, snapshot, "PUT", "stock_availables", stock_id, body=payload)
            after = self.get("stock_availables", stock_id)
            save_private(snapshot / "after.xml", after.encode("utf-8"))
            verified = parse_xml(after).find("stock_available")
            require(verified is not None and product_state(verified) == expected,
                    "Stock verification failed or unrelated stock fields changed.")
        except ClientError as error:
            raise ClientError("Stock update or verification failed. The addition may have applied; inspect "
                              "the stock before retrying. " + str(error)) from None
        return current, updated, snapshot

    def deactivate_product(self, record_id, site_alias):
        return self._update_product(record_id, {"active": "0"}, site_alias)

    def set_product_copy(self, record_id, language_id, short=None, long=None, title=None, snippet=None, site_alias=None):
        """Update product copy with a small allowlist of semantic HTML elements."""
        require(type(language_id) is int and language_id > 0, "Invalid language ID.")
        for markup, limit in ((short, 800), (long, 16000)):
            if markup is None:
                continue
            require(isinstance(markup, str) and 0 < len(markup) <= limit
                    and "<!" not in markup and "<?" not in markup, "Invalid HTML fragment.")
            try:
                fragment = ElementTree.fromstring("<root>" + markup + "</root>")
            except ElementTree.ParseError:
                raise ClientError("Malformed HTML fragment.") from None
            require(len(fragment) and all(node.tag in {"p", "h2", "h3", "ul", "li", "strong", "em"}
                                          and not node.attrib for child in fragment for node in child.iter()),
                    "Unsupported markup in product copy.")
        for value, limit in ((title, 255), (snippet, 512)):
            if value is None:
                continue
            require(isinstance(value, str) and 0 < len(value.strip()) <= limit
                    and not re.search(r"[<>={}\x00-\x1f]", value), "Invalid metadata.")
        changes = {k: v for k, v in (("description_short", short), ("description", long),
                                      ("meta_title", title), ("meta_description", snippet)) if v is not None}
        require(changes, "Choose at least one translated field.")
        return self._update_product(record_id, changes, site_alias, language_id)

    def set_price(self, record_id, price_excl_tax, site_alias):
        """Set only the base price excluding tax in the shop's default currency."""
        require(isinstance(price_excl_tax, str)
                and re.fullmatch(r"[0-9]{1,13}(?:\.[0-9]{1,6})?", price_excl_tax),
                "Price must be non-negative decimal text with at most six decimal places.")
        value = format(Decimal(price_excl_tax), ".6f")
        return self._update_product(record_id, {"price": value}, site_alias)

    def _update_product(self, record_id, changes, site_alias, language_id=None):
        """Prepare, snapshot, apply once and verify a targeted product change."""
        require(type(record_id) is int and 1 <= record_id <= 2147483647, "Invalid record ID.")
        require(isinstance(site_alias, str) and ALIAS.fullmatch(site_alias), "Invalid site alias.")
        require(self.shop_id is not None, "Product updates require an explicit internal shop ID.")
        resource = parse_xml(self.get()).find("api/products")
        require(resource is not None and resource.get("get") == "true"
                and resource.get("put") == "true", "Product read/update access is unavailable.")
        schema = parse_xml(self.get("products", params={"schema": "synopsis"})).find("product")
        require(schema is not None, "Product schema is unavailable.")
        for field, value in changes.items():
            field_schema = schema.find(field)
            expected_format = {"reference": "isReference", "price": "isPrice", "id_manufacturer": "isUnsignedId",
                               "active": "isBool", "description": "isCleanHtml",
                               "description_short": "isCleanHtml"}.get(field, "isGenericName")
            require(field_schema is not None and not is_read_only(field_schema)
                    and field_schema.get("format") == expected_format,
                    "Requested field is not supported for this update.")
            maximum = field_schema.get("maxSize", {"reference": "64", "description": "16000",
                                                   "description_short": "800", "meta_description": "512"}.get(field, "255"))
            require(maximum.isdigit() and len(value) <= int(maximum),
                    "Requested value exceeds the schema limit.")
        if "reference" in changes:
            collisions = parse_xml(self.get("products", params={
                "filter[reference]": "[" + changes["reference"] + "]",
                "display": "[id]", "limit": "0,2",
            })).find("products")
            require(collisions is not None and all(
                (node.findtext("id") or node.get("id")) == str(record_id) for node in collisions),
                "Reference already belongs to another product, or uniqueness could not be checked.")
        before = self.get("products", record_id)
        original = parse_xml(before)
        product = original.find("product")
        require(product is not None and product.findtext("id") == str(record_id),
                "Unexpected product response.")
        original_state = product_state(product)
        previous = {}
        for field, value in changes.items():
            nodes = product.findall(field)
            require(len(nodes) == 1, "Requested product field is missing or ambiguous.")
            target = nodes[0]
            if language_id is not None:
                translations = target.findall("language")
                ids = [node.get("id") for node in translations]
                require(len(ids) == len(set(ids)), "Product language IDs are ambiguous.")
                matches = [node for node in translations if node.get("id") == str(language_id)]
                require(len(matches) == 1, "Requested language is absent from the product field.")
                target = matches[0]
            require(not list(target), "Unexpected nested content in the requested field.")
            previous[field] = target.text or ""
            target.text = value
        expected = product_state(product)
        if "id_manufacturer" in changes and "manufacturer_name" in original_state:
            manufacturer = parse_xml(self.get("manufacturers", int(changes["id_manufacturer"]))).find("manufacturer")
            require(manufacturer is not None and manufacturer.findtext("id") == changes["id_manufacturer"]
                    and bool(manufacturer.findtext("name")), "Manufacturer verification response is invalid.")
            expected["manufacturer_name"] = (manufacturer.findtext("name"), ())
        if expected == original_state:
            return None
        writable_fields = {field.tag for field in schema if not is_read_only(field)} | {"id"}
        # Virtual setters and associations can change other records during a PUT.
        untouched = {"position_in_category", "id_default_image", "id_default_combination",
                     "type", "associations"}
        for field in list(product):
            if (field.tag not in writable_fields or field.tag in untouched
                    or (field.tag == "low_stock_threshold" and not field.text)):
                product.remove(field)
        for node in original.iter():
            node.attrib = {"id": node.get("id")} if node.tag == "language" and node.get("id") else {}
        payload = ElementTree.tostring(original, encoding="utf-8", xml_declaration=True)
        require(len(payload) <= MAX_RESPONSE_BYTES, "Product XML exceeds the update size limit.")
        directory = ROOT / "local" / "changes"
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        snapshot = Path(tempfile.mkdtemp(prefix=site_alias + "-product-" + str(record_id) + "-", dir=directory))
        save_private(snapshot / "before.xml", before.encode("utf-8"))
        save_private(snapshot / "request.xml", payload)
        save_private(snapshot / "plan.json", json.dumps({
            "site": site_alias, "shop_id": self.shop_id, "product_id": record_id,
            "language_id": language_id, "changes": changes,
            "before": previous["reference"] if "reference" in changes else previous,
            "after": changes["reference"] if "reference" in changes else changes,
        }, indent=2).encode("utf-8"))
        latest = parse_xml(self.get("products", record_id)).find("product")
        require(latest is not None and product_state(latest) == original_state,
                "Product changed during preparation; update cancelled.")
        try:
            send_change(self, snapshot, "PUT", "products", record_id, body=payload)
            after = self.get("products", record_id)
        except ClientError as error:
            raise ClientError("Update or verification failed. The write may have applied; inspect the product before retrying. "
                              + str(error)) from None
        save_private(snapshot / "after.xml", after.encode("utf-8"))
        verified = parse_xml(after).find("product")
        require(verified is not None, "Product verification response is missing.")
        actual = product_state(verified)
        expected.pop("date_upd", None)
        actual.pop("date_upd", None)
        require(actual == expected, "Update verification failed or other product fields changed; inspect the local snapshots.")
        return snapshot


# Writable fields; parent keys identify a record and are fixed after creation.
CATALOG_ENTITIES = {
    "categories": ("category", {"id_parent", "active", "name", "link_rewrite", "description", "meta_title", "meta_description"}),
    "suppliers": ("supplier", {"name", "active", "description", "meta_title", "meta_description"}),
    "product_features": ("product_feature", {"name"}),
    "product_feature_values": ("product_feature_value", {"id_feature", "value"}),
    "product_options": ("product_option", {"group_type", "name", "public_name"}),
    "product_option_values": ("product_option_value", {"id_attribute_group", "name", "color"}),
    "combinations": ("combination", {"id_product", "reference", "price", "minimal_quantity", "option_values"}),
    "product_suppliers": ("product_supplier", {"id_product", "id_product_attribute", "id_supplier", "id_currency",
                                              "product_supplier_reference", "product_supplier_price_te"}),
}
PARENT_RESOURCES = {"id_parent": "categories", "id_feature": "product_features", "id_attribute_group": "product_options",
                    "id_product": "products", "id_supplier": "suppliers", "id_currency": "currencies"}
CATALOG_TEXT = {"name", "public_name", "value", "link_rewrite", "description", "meta_title", "meta_description"}


def catalog_id(value):
    require(type(value) is int and 0 < value <= 2147483647, "Expected a positive integer ID.")
    return str(value)


def catalog_record(client, resource, identifier):
    tag = {"products": "product", "currencies": "currency", "shops": "shop"}.get(resource)
    if tag is None:
        tag = CATALOG_ENTITIES[resource][0]
    catalog_id(identifier)
    xml = client.get(resource, identifier)
    record = parse_xml(xml).find(tag)
    require(record is not None and record.findtext("id") == str(identifier), "Referenced record ID mismatch.")
    return xml, record


def catalog_schema(client, resource, method):
    rights = parse_xml(client.get()).find("api/" + resource)
    require(rights is not None and all(rights.get(k) == "true" for k in ("get", method.lower())),
            "Missing catalog resource rights.")
    tag = "product" if resource == "products" else CATALOG_ENTITIES[resource][0]
    schema = parse_xml(client.get(resource, params={"schema": "synopsis"})).find(tag)
    require(schema is not None, "Catalog schema unavailable.")
    return schema


def catalog_field(name, value, schema, translated):
    if translated:
        require(isinstance(value, dict) and value, "Expected translations keyed by language ID.")
        result = {}
        valid = {n.get("id") for n in schema.findall("language")}
        for language, text in value.items():
            require(isinstance(language, str) and language in valid, "Unknown language ID.")
            result[language] = catalog_field(name, text, schema, False)
        return result
    if name in CATALOG_TEXT or name in {"reference", "product_supplier_reference"}:
        maximum = {"description": 16000, "meta_description": 512, "reference": 64,
                   "product_supplier_reference": 64}.get(name, 255)
        live_max = schema.get("maxSize")
        if live_max is not None:
            require(live_max.isdigit(), "Unexpected field length in catalog schema.")
            maximum = min(maximum, int(live_max))
        require(isinstance(value, str) and value.strip() and len(value) <= maximum
                and not re.search(r"[<>{}=\x00-\x1f\x7f]", value), "Invalid catalog text.")
        if name == "link_rewrite":
            require(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", value), "Invalid URL slug.")
        return value
    if name == "active":
        require(type(value) is bool, "Expected a JSON boolean.")
        return str(int(value))
    if name == "group_type":
        require(value in ("select", "radio", "color"), "Invalid option group type.")
        return value
    if name == "color":
        require(isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value), "Expected #RRGGBB.")
        return value
    if name in ("price", "product_supplier_price_te"):
        require(isinstance(value, str) and re.fullmatch(r"-?[0-9]{1,13}(?:\.[0-9]{1,6})?", value)
                and (name == "price" or Decimal(value) >= 0), "Expected decimal price text.")
        return format(Decimal(value), ".6f")
    if name == "id_product_attribute" and type(value) is int and value == 0:
        return "0"
    return catalog_id(value)


def catalog_state(record):
    state = product_state(record)
    state.pop("date_upd", None)
    state.pop("associations", None)
    for group in record.findall("associations/*"):
        state["associations/" + group.tag] = sorted(tuple(sorted((c.tag, c.text or "") for c in row)) for row in group)
    return state


def catalog_submit(client, site, resource, schema, record, before, group=None):
    identifier = int(record.findtext("id")) if before else None
    expected = catalog_state(record)
    method = "PUT" if before else "POST"
    # The supplier slug is computed from the name on read.
    if resource == "suppliers":
        expected.pop("link_rewrite", None)
    for child in list(record):
        field = schema.find(child.tag)
        if child.tag == "associations" and group:
            for association in list(child):
                if association.tag != group:
                    child.remove(association)
        elif child.tag != "id" and (field is None or is_read_only(field) or child.tag == "associations"
                or (resource == "products" and child.tag in {"position_in_category", "id_default_image", "id_default_combination", "type"})
                or (resource == "suppliers" and child.tag == "link_rewrite")
                or (child.tag == "low_stock_threshold" and not child.text)):
            record.remove(child)
    for node in record.iter():
        node.attrib = {"id": node.get("id")} if node.tag == "language" else {}
    root = ElementTree.Element("prestashop")
    root.append(record)
    payload = ElementTree.tostring(root, encoding="utf-8", xml_declaration=True)
    directory = ROOT / "local" / "changes"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    snapshot = Path(tempfile.mkdtemp(prefix=site + "-" + resource + "-", dir=directory))
    save_private(snapshot / "request.xml", payload)
    if before:
        save_private(snapshot / "before.xml", before.encode())
        _, current = catalog_record(client, resource, identifier)
        require(product_state(current) == product_state(parse_xml(before)[0]), "Catalog record changed before update.")
    try:
        response = send_change(client, snapshot, method, resource, identifier, body=payload)
        if identifier is None:
            save_private(snapshot / "response.xml", response.encode())
            raw = parse_xml(response).findtext(record.tag + "/id", "")
            require(raw.isascii() and raw.isdigit(), "Invalid created record ID.")
            identifier = int(raw)
        after, actual = catalog_record(client, resource, identifier)
        save_private(snapshot / "after.xml", after.encode())
        observed = catalog_state(actual)
        for name, value in expected.items():
            if not before and name in CATALOG_TEXT and value[1]:
                require(set(value[1]).issubset(observed.get(name, ("", ()))[1]), "Translation verification failed.")
            elif name in ("price", "product_supplier_price_te"):
                require(creation_fields_match(actual, {name: value[0]}), "Price verification failed.")
            else:
                require(observed.get(name) == value, "Verification failed for " + name)
    except ClientError as error:
        raise ClientError("Write may have applied. Inspect local evidence before retrying. " + str(error)) from None
    return identifier


def related_rows(client, resource, filters):
    params = {"filter[" + key + "]": "[" + str(value) + "]" for key, value in filters.items()}
    params.update(display="full", limit="0,101")
    rows = parse_xml(client.get(resource, params=params)).find(resource)
    require(rows is not None and len(rows) <= 100, "Incomplete related-record lookup.")
    return rows


def catalog_write(client, site, resource, changes, identifier=None):
    require(resource in CATALOG_ENTITIES and ALIAS.fullmatch(site) and client.shop_id, "Invalid catalog scope.")
    tag, allowed = CATALOG_ENTITIES[resource]
    require(isinstance(changes, dict) and changes and set(changes) <= allowed, "Unsupported catalog fields.")
    schema = catalog_schema(client, resource, "PUT" if identifier is not None else "POST")
    before, record = catalog_record(client, resource, identifier) if identifier is not None else (None, ElementTree.Element(tag))
    if before:
        require(not (set(changes) & {"id_parent", "id_feature", "id_attribute_group", "id_product", "id_product_attribute",
                                     "id_supplier", "group_type"}), "Parent and identity fields cannot be reassigned.")
        if resource == "categories":
            require(record.findtext("is_root_category") == "0" and record.findtext("id_parent") not in (None, "0"),
                    "Root category is protected.")
    else:
        required = {f.tag for f in schema if f.get("required") == "true"}
        if resource == "categories":
            required.add("id_parent")
        if resource == "combinations":
            required.add("option_values")
        require(required <= set(changes), "Missing required catalog fields.")
    for name, value in changes.items():
        if name == "option_values":
            continue
        field = schema.find(name)
        require(field is not None and not is_read_only(field), "Unsupported schema field.")
        content = catalog_field(name, value, field, field.find("language") is not None)
        if name in PARENT_RESOURCES:
            catalog_record(client, PARENT_RESOURCES[name], int(content))
        node = record.find(name)
        if node is None:
            require(not before, "Field missing from existing record.")
            node = ElementTree.SubElement(record, name)
        if isinstance(content, dict):
            for lang, text in content.items():
                child = node.find("language[@id='%s']" % lang)
                if child is None:
                    require(not before, "Missing language in record.")
                    child = ElementTree.SubElement(node, "language", id=lang)
                child.text = text
        else:
            node.text = content
    group = None
    if resource == "product_suppliers" and not before:
        keys = {k: changes[k] for k in ("id_product", "id_product_attribute", "id_supplier")}
        if keys["id_product_attribute"]:
            _, combo = catalog_record(client, "combinations", keys["id_product_attribute"])
            require(combo.findtext("id_product") == str(keys["id_product"]), "Combination belongs to another product.")
        rows = related_rows(client, resource, keys)
        if len(rows):
            require(len(rows) == 1, "Ambiguous supplier association.")
            existing = rows[0]
            raw_id = existing.findtext("id", "")
            require(raw_id.isdigit() and all(existing.findtext(k) == str(v) for k, v in keys.items()),
                    "Inconsistent supplier lookup.")
            for key in changes.keys() - keys.keys():
                text = record.findtext(key)
                if key == "product_supplier_price_te":
                    require(re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", existing.findtext(key, "")) and
                            Decimal(existing.findtext(key)) == Decimal(text), "Existing supplier price differs.")
                else:
                    require(existing.findtext(key) == text, "Existing supplier details differ; use catalog-update.")
            return int(raw_id)
    if "option_values" in changes:
        group = "product_option_values"
        require(schema.find("associations/" + group) is not None, "Option associations unavailable.")
        option_ids = changes["option_values"]
        require(isinstance(option_ids, list) and option_ids and len(option_ids) <= 100, "Expected option IDs.")
        ids = [catalog_id(n) for n in option_ids]
        groups = [catalog_record(client, group, n)[1].findtext("id_attribute_group") for n in option_ids]
        require(all(g and g.isdigit() and int(g) > 0 for g in groups) and len(groups) == len(set(groups)),
                "Use one value per option group.")
        product_id = int(record.findtext("id_product"))
        _, parent = catalog_record(client, "products", product_id)
        require(parent.findtext("type") == "simple" and parent.findtext("is_virtual") == "0",
                "Combination requires a physical product.")
        for combo in related_rows(client, resource, {"id_product": product_id}):
            if combo.findtext("id") == str(identifier):
                continue
            values = combo.findall("associations/product_option_values/product_option_value/id")
            if not values:
                _, full = catalog_record(client, resource, int(combo.findtext("id")))
                values = full.findall("associations/product_option_values/product_option_value/id")
            require(values and {v.text for v in values} != set(ids), "Duplicate or unverifiable combination.")
        associations = record.find("associations")
        if associations is None:
            associations = ElementTree.SubElement(record, "associations")
        node = associations.find(group)
        if node is None:
            node = ElementTree.SubElement(associations, group)
        node.clear()
        for value in ids:
            ElementTree.SubElement(ElementTree.SubElement(node, "product_option_value"), "id").text = value
    if before and catalog_state(record) == catalog_state(parse_xml(before)[0]):
        return identifier
    return catalog_submit(client, site, resource, schema, record, before, group)


def catalog_associate(client, site, product_id, relation, data):
    require(client.shop_id and ALIAS.fullmatch(site), "Explicit shop scope required.")
    catalog_id(product_id)
    if relation == "supplier":
        fields(data, {"id_supplier"}, {"id_product_attribute", "id_currency", "product_supplier_reference", "product_supplier_price_te"})
        return catalog_write(client, site, "product_suppliers", {"id_product_attribute": 0, **data, "id_product": product_id})
    require(relation in ("category", "feature"), "Unsupported association.")
    field = "category_id" if relation == "category" else "value_id"
    fields(data, {field}, {"complete_view_confirmed"})
    confirmed = data.get("complete_view_confirmed") is True
    if not confirmed and getattr(client, "preview", False) is not True:
        raise ClientError("Complete association visibility is unverified. Use --preview to inspect visible links.")
    value = catalog_id(data[field])
    schema = catalog_schema(client, "products", "PUT")
    before, product = catalog_record(client, "products", product_id)
    if relation == "category":
        catalog_record(client, "categories", data[field])
        group, row, addition = "categories", "category", {"id": value}
    else:
        _, item = catalog_record(client, "product_feature_values", data[field])
        feature = item.findtext("id_feature", "")
        require(feature.isdigit() and int(feature) > 0 and item.findtext("custom") == "0",
                "Expected a predefined feature value.")
        catalog_record(client, "product_features", int(feature))
        group, row, addition = "product_features", "product_feature", {"id": feature, "id_feature_value": value}
    node = product.find("associations/" + group)
    require(schema.find("associations/" + group) is not None, "Missing association in the live schema.")
    if node is None:
        require(relation == "feature", "Missing product category list.")
        associations = product.find("associations")
        require(associations is not None, "Product representation lacks association data.")
        node = ElementTree.SubElement(associations, group)
    if relation == "category":
        default = product.findtext("id_category_default")
        require(default and default in [c.findtext("id") for c in node], "Incomplete product category list.")
    if not confirmed:
        raise PreviewReady({"kind": "visible associations only", "product_id": product_id, "shop_id": client.shop_id,
                            "visible": [dict((f.tag, f.text) for f in item) for item in node],
                            "requested": addition, "applicable": False})
    for entry in node:
        require(entry.tag == row and {f.tag for f in entry} == set(addition)
                and all((f.text or "").isdigit() for f in entry), "Unrecognized association data.")
        if all(entry.findtext(k) == v for k, v in addition.items()):
            return product_id
    entry = ElementTree.SubElement(node, row)
    for name, text in addition.items():
        ElementTree.SubElement(entry, name).text = text
    return catalog_submit(client, site, "products", schema, product, before, group)


def creation_fields_match(entity, fields):
    for name, expected in fields.items():
        actual = entity.findtext(name)
        if name in {"price", "reduction"}:
            if actual is None or not re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", actual):
                return False
            if Decimal(actual) != Decimal(expected):
                return False
        elif actual != expected:
            return False
    return True


def validate_png(content):
    """Check PNG framing, checksums and bounded dimensions before API calls."""
    require(0 < len(content) <= MAX_IMAGE_BYTES and content[:8] == b"\x89PNG\r\n\x1a\n",
            "Expected a PNG image no larger than 8 MiB.")
    offset = 8
    dimensions = None
    has_data = False
    while offset + 12 <= len(content):
        size = struct.unpack(">I", content[offset:offset + 4])[0]
        kind = content[offset + 4:offset + 8]
        end = offset + 12 + size
        require(end <= len(content), "Truncated PNG chunk.")
        data = content[offset + 8:offset + 8 + size]
        checksum = struct.unpack(">I", content[end - 4:end])[0]
        require(zlib.crc32(kind + data) & 0xffffffff == checksum, "Invalid PNG checksum.")
        if dimensions is None:
            require(kind == b"IHDR" and size == 13, "Invalid PNG header.")
            dimensions = struct.unpack(">II", data[:8])
            width, height = dimensions
            require(1 <= width <= 8192 and 1 <= height <= 8192 and width * height <= 16000000,
                    "PNG dimensions exceed the supported limit.")
        elif kind == b"IHDR":
            raise ClientError("Duplicate PNG header.")
        if kind == b"IDAT":
            has_data = True
        if kind == b"IEND":
            require(size == 0 and end == len(content) and has_data, "Invalid PNG ending.")
            return dimensions
        offset = end
    raise ClientError("Incomplete PNG image.")


def product_image_ids(product):
    values = [node.findtext("id") for node in product.findall("associations/images/image")]
    require(all(value is not None and value.isdigit() and 1 <= int(value) <= 2147483647
                for value in values) and len(values) == len(set(values)), "Invalid product image IDs.")
    return [int(value) for value in values]


def is_read_only(field):
    return any(field.get(name, "").lower() == "true" for name in ("readOnly", "read_only"))


def product_state(product):
    """Compare values and child order without response-only XML attributes."""
    def value(node):
        text = node.text or ""
        if list(node) and not text.strip():
            text = ""
        return (text, tuple((child.tag, child.get("id"), value(child)) for child in node))
    return {node.tag: value(node) for node in product}


def save_private(path, content):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(content)


def parse_xml(response):
    require(not re.search(r"<!\s*(DOCTYPE|ENTITY)", response, re.IGNORECASE),
            "XML declarations with external entities are not supported.")
    try:
        root = ElementTree.fromstring(response)
    except ElementTree.ParseError:
        raise ClientError("Expected a valid Webservice XML response.") from None
    require(root.tag == "prestashop", "Endpoint did not return a PrestaShop response.")
    return root


def query_parameters(args):
    require(args.resource == "" or FIELD.fullmatch(args.resource), "Invalid resource name.")
    require(args.id is None or 1 <= args.id <= 2147483647, "Invalid record ID.")
    require(1 <= args.limit <= 100 and 0 <= args.offset <= 2147483647,
            "Invalid pagination: limit must be 1-100 and offset non-negative.")
    require(not (args.id is not None and args.schema), "Cannot combine an ID and schema.")
    if not args.resource or args.schema:
        require(args.id is None and not args.filter and args.display is None
                and args.sort is None and args.offset == 0 and args.limit == 20
                and args.format == "XML", "Root/schema queries require XML and no list options.")
        require(bool(args.resource) or not args.schema, "A schema requires a resource.")
        return {"schema": args.schema} if args.schema else {}
    require(args.display is None or args.display == "full" or re.fullmatch(
        r"\[[a-z][a-z0-9_]*(?:,[a-z][a-z0-9_]*)*\]", args.display), "Invalid field selection.")
    require(args.sort is None or re.fullmatch(
        r"\[[a-z][a-z0-9_]*_(?:ASC|DESC)(?:,[a-z][a-z0-9_]*_(?:ASC|DESC))*\]", args.sort),
        "Invalid sort expression.")
    result = {"output_format": args.format}
    if args.id is None:
        result["limit"] = "{},{}".format(args.offset, args.limit)
        result["sort"] = args.sort or "[id_ASC]"
    else:
        require(not args.filter and args.sort is None and args.offset == 0 and args.limit == 20,
                "Record reads cannot include list filters, sorting or pagination.")
    if args.display:
        result["display"] = args.display
    for expression in args.filter:
        name, separator, value = expression.partition("=")
        require(separator and FIELD.fullmatch(name) and 1 <= len(value) <= 256
                and re.fullmatch(r"[A-Za-z0-9 _.,:%+\[\]|!*()-]+", value),
                "Invalid filter. Use field=value with supported ASCII filter tokens.")
        require("filter[{}]".format(name) not in result, "Duplicate filter field.")
        result["filter[{}]".format(name)] = value
    return result


def read_catalog_input(path, required=None):
    with Path(path).open("rb") as stream:
        data = stream.read(131073)
    require(len(data) <= 131072, "Catalog input exceeds 128 KiB.")
    try:
        payload = json.loads(data.decode("utf-8"), object_pairs_hook=unique_object)
    except (UnicodeError, ValueError, RecursionError):
        raise ClientError("Invalid UTF-8 JSON input.") from None
    require(isinstance(payload, dict) and payload, "Expected a nonempty JSON object.")
    if required is not None:
        fields(payload, required)
    return payload


class PreviewReady(Exception):
    def __init__(self, details):
        self.details = details


def xml_values(node):
    if not len(node):
        return node.text or ""
    if all(child.tag == "language" for child in node):
        return {child.get("id"): child.text or "" for child in node}
    return [{child.tag: xml_values(child)} for child in node]


def change_fields(payload, previous):
    changes = {}
    for node in payload:
        old = previous.find(node.tag) if previous is not None else None
        value = xml_values(node)
        if node.tag == "associations":
            for group in node:
                before = old.find(group.tag) if old is not None else None
                changes["associations/" + group.tag] = [xml_values(before) if before is not None else [], xml_values(group)]
        elif old is None or xml_values(old) != value:
            if old is not None and len(node) and all(c.tag == "language" for c in node):
                old_values = xml_values(old)
                for lang, translated in value.items():
                    if old_values.get(lang) != translated:
                        changes[node.tag + "/language/" + lang] = [old_values.get(lang), translated]
            else:
                changes[node.tag] = [None if old is None else xml_values(old), value]
    return changes


def send_change(client, snapshot, method, resource, *ids, **request):
    image = request.get("image_product_id")
    previous = snapshot / "before.xml"
    before = parse_xml(previous.read_text())[0] if previous.exists() else None
    plan = json.loads((snapshot / "plan.json").read_text()) if (snapshot / "plan.json").exists() else {}
    changes = {} if image else change_fields(parse_xml(request["body"].decode())[0], before)
    info = {"site": getattr(client, "site_alias", None) or plan.get("site"), "shop_id": client.shop_id,
            "endpoint": getattr(client, "endpoint", None), "method": method, "resource": resource,
            "id": ids[0] if ids else None, "changes": changes}
    if image:
        info.update(product_id=image, width=plan["width"], height=plan["height"], sha256=plan["sha256"])
    for name in ("product_id", "combination_id", "stock_id", "language_id"):
        if name in plan:
            info[name] = plan[name]
    if getattr(client, "preview", False) is True:
        info.pop("endpoint")
        if getattr(client, "operation", "") == "set-brand" and resource == "manufacturers":
            info["next_step"] = "Associate the newly created brand with the requested product."
        raise PreviewReady(info)
    save_private(snapshot / "attempt.json", json.dumps(info).encode())
    print("Change directory: " + snapshot.name, file=sys.stderr)
    response = client._request(method, resource, *ids, **request)
    return response


def doctor(client, resource):
    require(FIELD.fullmatch(resource), "Invalid resource name.")
    root = parse_xml(client.get()).find("api")
    require(root is not None, "Missing Webservice listing.")
    entry = root.find(resource)
    result = {"site": client.site_alias, "shop_id": client.shop_id, "resource": resource,
              "advertised_methods": [m.upper() for m in ("get", "post", "put", "patch", "delete")
                                     if entry is not None and entry.get(m) == "true"]}
    if "GET" in result["advertised_methods"]:
        try:
            listing = parse_xml(client.get(resource, params={"display": "[id]", "limit": "0,1"}))
            result["read_verified"] = listing.find(resource) is not None
        except ClientError:
            result["read_verified"] = False
    else:
        result["read_verified"] = False
    languages = root.find("languages")
    if languages is not None and languages.get("get") == "true":
        try:
            rows = parse_xml(client.get("languages", params={"display": "[id,iso_code]", "limit": "0,100"}))
            result["languages"] = [{"id": e.findtext("id"), "iso": e.findtext("iso_code")}
                                   for e in rows.findall("languages/language")]
        except ClientError:
            result["languages_read_verified"] = False
    return result


def verify_change(client, name):
    require(isinstance(name, str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,200}", name), "Invalid change directory.")
    directory = ROOT / "local" / "changes" / name
    require(not directory.is_symlink() and (directory / "attempt.json").is_file(), "No recorded write attempt.")
    info = json.loads((directory / "attempt.json").read_text())
    require((info["site"], info["shop_id"], info["endpoint"]) == (client.site_alias, client.shop_id, client.endpoint),
            "Change belongs to another site or shop.")
    uncertain = "Uncertain: current state does not establish the outcome. Do not retry automatically."
    if info["resource"] == "images":
        result = directory / "result.json"
        if not result.is_file():
            return uncertain
        identifier = json.loads(result.read_text())["image_id"]
        product = parse_xml(client.get("products", info["product_id"])).find("product")
        return "Confirmed: verified image remains associated." if product is not None and identifier in product_image_ids(product) else uncertain
    identifier = info["id"]
    if info["method"] == "POST":
        response = directory / "response.xml"
        if not response.is_file():
            return uncertain
        raw = parse_xml(response.read_text())[0].findtext("id", "")
        if not raw.isdigit():
            return uncertain
        identifier = int(raw)
    catalog_id(identifier)
    current = parse_xml(client.get(info["resource"], identifier))[0]
    if current.findtext("id") != str(identifier) or not info["changes"]:
        return uncertain
    if info["resource"] == "stock_availables":
        scope = {"id_product": info["product_id"], "id_product_attribute": info["combination_id"],
                 "id_shop": info["shop_id"], "id_shop_group": 0, "depends_on_stock": 0}
        if any(current.findtext(field) != str(value) for field, value in scope.items()):
            return uncertain
    for path, (_, expected) in info["changes"].items():
        if "/language/" in path:
            field, lang = path.split("/language/")
            node = current.find(field + "/language[@id='" + lang + "']")
        else:
            node = current.find(path)
        if node is None:
            return uncertain
        actual = xml_values(node)
        if path in ("price", "reduction", "product_supplier_price_te") and actual and expected:
            if Decimal(actual) == Decimal(expected):
                continue
        if actual != expected:
            return uncertain
    return "Confirmed: current values match the recorded intent. This does not prove which request set them."


def make_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="Create private configuration without overwriting it")
    commands.add_parser("sites", help="List site and profile aliases without credentials")
    for command in ("doctor", "verify-change", "check", "get", "set-reference", "set-meta", "upload-image", "set-price", "add-stock", "set-brand", "create-discount",
                    "set-product-copy", "create-virtual-draft", "create-physical-draft", "deactivate-product",
                    "catalog-create", "catalog-update", "catalog-associate"):
        sub = commands.add_parser(command)
        sub.add_argument("--site", required=True)
        sub.add_argument("--credential", required=True)
        if command not in ("doctor", "verify-change", "check", "get"):
            sub.add_argument("--preview", action="store_true", help="Inspect the proposed change using GET only")
        if command == "doctor":
            sub.add_argument("--resource", default="products")
        if command == "verify-change":
            sub.add_argument("--change", required=True, help="Local change directory name")
        if command in ("catalog-create", "catalog-update"):
            sub.add_argument("resource", choices=sorted(CATALOG_ENTITIES))
        if command == "catalog-associate":
            sub.add_argument("relation", choices=("category", "feature", "supplier"))
        if command in ("catalog-update", "catalog-associate"):
            sub.add_argument("--id", type=int, required=True)
        if command in ("set-product-copy", "create-virtual-draft", "create-physical-draft",
                       "catalog-create", "catalog-update", "catalog-associate"):
            sub.add_argument("--file", required=True, help="UTF-8 JSON document")
        if command in ("set-product-copy", "deactivate-product"):
            sub.add_argument("--id", type=int, required=True)
        if command == "set-product-copy":
            sub.add_argument("--language-id", type=int, required=True)
        if command == "set-reference":
            sub.add_argument("--id", type=int, required=True)
            sub.add_argument("--reference", required=True)
        if command == "set-meta":
            sub.add_argument("--id", type=int, required=True)
            sub.add_argument("--language-id", type=int, required=True)
            sub.add_argument("--title", required=True)
            sub.add_argument("--description", required=True)
        if command == "set-brand":
            sub.add_argument("--id", type=int, required=True)
            sub.add_argument("--name", required=True)
        if command == "create-discount":
            sub.add_argument("--id", type=int, required=True)
            sub.add_argument("--percent", required=True)
            sub.add_argument("--from", dest="start", required=True)
            sub.add_argument("--to", dest="end", required=True)
        if command == "add-stock":
            sub.add_argument("--id", type=int, required=True)
            sub.add_argument("--amount", type=int, required=True)
            sub.add_argument("--combination-id", type=int, default=0)
        if command == "set-price":
            sub.add_argument("--id", type=int, required=True)
            sub.add_argument("--price-excl-tax", required=True)
        if command == "upload-image":
            sub.add_argument("--id", type=int, required=True)
            sub.add_argument("--file", required=True)
        if command == "get":
            sub.add_argument("resource", nargs="?", default="")
            sub.add_argument("--id", type=int)
            sub.add_argument("--schema", choices=("blank", "synopsis"))
            sub.add_argument("--display")
            sub.add_argument("--filter", action="append", default=[])
            sub.add_argument("--sort")
            sub.add_argument("--limit", type=int, default=20)
            sub.add_argument("--offset", type=int, default=0)
            sub.add_argument("--format", choices=("XML", "JSON"), default="XML")
    return parser


def main(argv=None):
    args = make_parser().parse_args(argv)
    try:
        if args.command == "init":
            initialize()
            return 0
        data = load_config()
        if args.command == "sites":
            for alias, site in data["sites"].items():
                print("{} | {} | PS {} | shop {} | profiles: {}".format(
                    alias, site["environment"], site["prestashop_version"],
                    site["shop_id"], ", ".join(site["credentials"])))
            return 0
        require(args.site in data["sites"], "Unknown site alias. Use sites to list valid aliases.")
        site = data["sites"][args.site]
        require(args.credential in site["credentials"], "Unknown credential profile.")
        params = query_parameters(args) if args.command == "get" else {}
        client = LegacyWebserviceClient(site, site["credentials"][args.credential])
        client.preview = getattr(args, "preview", False)
        client.site_alias = args.site
        client.operation = args.command
        if args.command == "doctor":
            print(json.dumps(doctor(client, args.resource), indent=2))
            return 0
        if args.command == "verify-change":
            result = verify_change(client, args.change)
            print(result)
            return 0 if result.startswith("Confirmed") else 1
        if args.command == "set-product-copy":
            data = read_catalog_input(args.file)
            fields(data, set(), {"short", "long", "title", "snippet"})
            require(all(isinstance(v, str) for v in data.values()), "Expected text for each selected field.")
            client.set_product_copy(args.id, args.language_id, site_alias=args.site, **data)
            print("Product descriptions and metadata verified.")
            return 0
        if args.command in ("catalog-create", "catalog-update", "catalog-associate"):
            data = read_catalog_input(args.file)
            if args.command == "catalog-associate":
                identifier = catalog_associate(client, args.site, args.id, args.relation, data)
            else:
                identifier = catalog_write(client, args.site, args.resource, data, getattr(args, "id", None))
            print("Catalog record {} verified.".format(identifier))
            return 0
        if args.command in ("create-virtual-draft", "create-physical-draft"):
            data = read_catalog_input(args.file, {"reference", "texts", "categories", "brand_id", "tax_group"})
            identifier, _ = client.create_product_draft(args.site, physical=args.command == "create-physical-draft", **data)
            print("Inactive product draft {} created and verified.".format(identifier))
            return 0
        if args.command == "deactivate-product":
            client.deactivate_product(args.id, args.site)
            print("Product inactive status verified.")
            return 0
        if args.command == "set-reference":
            snapshot = client.set_reference(args.id, args.reference, args.site)
            print("Reference updated and verified. Local snapshots saved." if snapshot else
                  "Reference already matches; no write performed.")
            return 0
        if args.command == "set-meta":
            snapshot = client.set_metadata(args.id, args.language_id, args.title, args.description, args.site)
            print("Metadata updated and verified. Local snapshots saved." if snapshot else
                  "Metadata already matches; no write performed.")
            return 0
        if args.command == "set-brand":
            brand_id, snapshot = client.set_brand(args.id, args.name, args.site)
            print("Brand {} associated and verified.".format(brand_id))
            return 0
        if args.command == "create-discount":
            discount_id, snapshot = client.create_discount(args.id, args.percent, args.start, args.end, args.site)
            print("Specific price {} {}.".format(discount_id, "created and verified" if snapshot else "already exists; no creation performed"))
            return 0
        if args.command == "add-stock":
            before, after, snapshot = client.add_stock(args.id, args.amount, args.site, args.combination_id)
            print("Quantity updated and verified: {} -> {}. Local snapshots saved.".format(before, after))
            return 0
        if args.command == "set-price":
            snapshot = client.set_price(args.id, args.price_excl_tax, args.site)
            print("Base price excluding tax updated and verified. Local snapshots saved." if snapshot else
                  "Price already matches; no write performed.")
            return 0
        if args.command == "upload-image":
            image_id, snapshot = client.upload_product_image(args.id, args.file, args.site)
            print("Image {} uploaded and verified. Local snapshots saved.".format(image_id))
            return 0
        result = client.get(args.resource, args.id, params) if args.command == "get" else client.get()
        if args.command == "check":
            require(parse_xml(result).find("api") is not None,
                    "Endpoint did not return a Webservice resource listing.")
            print("Connection succeeded. Individual resource permissions remain to be checked.")
        else:
            if args.format == "XML":
                parse_xml(result)
            else:
                try:
                    json.loads(result)
                except ValueError:
                    raise ClientError("Expected a valid JSON response.") from None
            print(result)
        return 0
    except PreviewReady as preview:
        print(json.dumps(preview.details, ensure_ascii=True, indent=2))
        return 0
    except (ClientError, OSError) as error:
        message = str(error) if isinstance(error, ClientError) else "Local filesystem operation failed."
        print("Error: " + message, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
