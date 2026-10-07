# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Arte e Informatica di Loris Modena e C. s.a.s.
"""Portable, read-only PrestaShop legacy Webservice client."""

import argparse
import base64
import json
import re
import ssl
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import (
    HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener,
)
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "local" / "shops.json"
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
    """HTTPS GET adapter; writes are intentionally unavailable in this scaffold."""

    def __init__(self, site, credential):
        self.endpoint = valid_url(site["base_url"]) + "api/"
        self.shop_id = site["shop_id"]
        self.key = credential["api_key"]
        require(KEY.fullmatch(self.key) is not None, "Replace the local key placeholder before connecting.")
        self.authorization = "Basic " + base64.b64encode(
            (self.key + ":").encode("ascii")).decode("ascii")
        self.opener = build_opener(
            ProxyHandler({}), HTTPSHandler(context=ssl.create_default_context()), NoRedirect())

    def get(self, resource="", record_id=None, params=None):
        require(isinstance(resource, str) and (resource == "" or FIELD.fullmatch(resource)),
                "Invalid resource name.")
        require(record_id is None or (type(record_id) is int and 1 <= record_id <= 2147483647),
                "Invalid record ID.")
        require(resource != "" or record_id is None, "A record ID requires a resource.")
        url = self.endpoint + resource
        if record_id is not None:
            url += "/" + str(record_id)
        query = dict(params or {})
        if self.shop_id is not None and resource:
            query["id_shop"] = str(self.shop_id)
        if query:
            url += "?" + urlencode(query)
        request = Request(url, headers={"Authorization": self.authorization,
                          "Accept": "application/xml, application/json",
                          "User-Agent": "PrestaShop-AI-Toolkit/initial"}, method="GET")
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


def make_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="Create private configuration without overwriting it")
    commands.add_parser("sites", help="List site and profile aliases without credentials")
    for command in ("check", "get"):
        sub = commands.add_parser(command)
        sub.add_argument("--site", required=True)
        sub.add_argument("--credential", required=True)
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
    except (ClientError, OSError) as error:
        message = str(error) if isinstance(error, ClientError) else "Local filesystem operation failed."
        print("Error: " + message, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
