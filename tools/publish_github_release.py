"""Inspect or publish an existing GitHub release through the shop module."""
import argparse
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
from contextlib import nullcontext
import tempfile
import time
from urllib.parse import urlsplit
import zipfile

import requests

from ps_api import CONFIG, LegacyWebserviceClient, load_config, parse_xml, unique_object


def github(*args):
    return subprocess.check_output(["gh", *args], text=True)


def publishing_target(endpoint, shop):
    target = urlsplit(endpoint)
    if target.scheme != "https" or not target.hostname or target.username is not None or target.fragment:
        raise ValueError("Use an HTTPS publishing URL without credentials or a fragment.")
    with CONFIG.with_name("publishing.json").open(encoding="utf-8") as source:
        origins = json.load(source, object_pairs_hook=unique_object)
    profile = origins["https://" + target.netloc.lower()][str(shop)]
    variable = profile["secret_env"]
    if not isinstance(variable, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", variable):
        raise ValueError("Invalid publishing secret variable name.")
    key = os.environ.get(variable, "")
    if not re.fullmatch("[0-9a-f]{64}", key):
        raise ValueError("Set the signing secret in the configured environment variable.")
    catalog = profile["catalog"]
    if catalog is None:
        return key, None, None
    site = load_config()["sites"][catalog["site"]]
    feature = catalog["feature_id"]
    if site["shop_id"] != shop or type(feature) is not int or feature < 1:
        raise ValueError("Invalid compatibility feature or shop scope.")
    return key, LegacyWebserviceClient(site, site["credentials"][catalog["credential"]]), feature


def check_shop_compatibility(client, product, expected, feature_id, proposed=None):
    record = parse_xml(client.get("products", product)).find("product")
    if record is None or record.findtext("id") != str(product):
        raise SystemExit("Cannot verify catalog product.")
    ids = proposed if proposed is not None else [
        int(feature.findtext("id_feature_value"))
        for feature in record.findall("associations/product_features/product_feature")
        if feature.findtext("id") == str(feature_id)
    ]
    values = []
    for value_id in ids:
        value = parse_xml(client.get("product_feature_values", value_id))
        item = value.find("product_feature_value")
        if item is None or item.findtext("id_feature") != str(feature_id):
            raise SystemExit("Invalid compatibility value association.")
        values.append([node.text for node in item.findall("value/language")])
    if len(values) != 1 or not values[0] or any(text != expected for text in values[0]):
        raise SystemExit(f"Review feature {feature_id} for product {product}. Expected {expected!r}, found {values!r}.")



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("endpoint", help="HTTPS publishing controller URL")
    parser.add_argument("repository", help="owner/name")
    parser.add_argument("tag")
    parser.add_argument("--shop", type=int, required=True)
    parser.add_argument("--compatibility", help="Reviewed product feature label, e.g. 'PrestaShop 1.7.8.11 - 9.x'")
    parser.add_argument("--edition-note", default="", help="Additional text for the edition note")
    parser.add_argument("--asset", help="Exact ZIP asset name if the release contains several")
    parser.add_argument("--icon", type=Path, help="Product PNG icon (up to 512 KiB and 1024 pixels per side)")
    parser.add_argument("--metadata", type=Path, help="JSON object of module fields to patch")
    parser.add_argument("--keep-languages", action="store_true", help="Preserve the existing supported-language list")
    parser.add_argument("--publish", action="store_true", help="Apply the preview")
    args = parser.parse_args()
    try:
        key, catalog_client, feature_id = publishing_target(args.endpoint, args.shop)
    except (OSError, KeyError, TypeError, ValueError):
        parser.error("Check local/publishing.json, the selected shop and the signing environment.")
    if not re.fullmatch(r"[\w-]+/[\w.-]+", args.repository) or not re.fullmatch(r"v?\d+\.\d+\.\d+", args.tag):
        parser.error("Invalid repository or version tag.")
    repo = json.loads(github("api", "repos/" + args.repository))
    release = json.loads(github("api", "repos/" + args.repository + "/releases/tags/" + args.tag))
    if release["draft"] or release["prerelease"] or release["tag_name"] != args.tag:
        parser.error("Select a published stable release.")
    base = {"repository": repo["full_name"], "repository_id": str(repo["id"])}

    def send(payload, path=None, icon=None, retry=True):
        body = json.dumps(payload, separators=(",", ":"), sort_keys=True)
        stamp = str(int(time.time()))
        signing_key = hashlib.sha256(key.encode()).hexdigest().encode()
        signature = hmac.new(signing_key, f"{args.shop}\n{stamp}\n{body}".encode(), "sha256").hexdigest()
        headers = {"X-ASL-Time": stamp, "X-ASL-Signature": signature}
        try:
            with path.open("rb") if path else nullcontext() as stream:
                files = {"asset": (path.name, stream)} if path else {}
                if icon is not None:
                    files["icon"] = ("icon.png", icon, "image/png")
                response = requests.post(args.endpoint, headers=headers, data={"request": body},
                                         files=files or None,
                                         timeout=(10, 180), allow_redirects=False)
        except (requests.Timeout, requests.ConnectionError):
            if retry:
                return send(payload, path, icon, False)
            raise
        if retry and response.status_code == 503:
            return send(payload, path, icon, False)
        if response.status_code != 200:
            raise SystemExit(f"Shop returned HTTP {response.status_code}: {response.text[:200]}")
        return response.json()

    state = send({**base, "action": "inspect"})
    assets = [a for a in release["assets"] if a["name"].endswith(".zip") and
              (args.asset is None or args.asset == a["name"])]
    if len(assets) != 1 or not re.fullmatch(r"[\w.-]+\.zip", assets[0]["name"]) or assets[0]["size"] > 64 * 1024**2:
        parser.error("Select one installable ZIP of at most 64 MiB.")
    asset = assets[0]
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / asset["name"]
        with path.open("wb") as destination:
            subprocess.run(["gh", "api", "-H", "Accept: application/octet-stream",
                            f"repos/{repo['full_name']}/releases/assets/{asset['id']}"], stdout=destination, check=True)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if asset.get("digest") != "sha256:" + digest:
            parser.error("GitHub asset digest missing or mismatched.")
        fields = json.loads(args.metadata.read_text()) if args.metadata else {}
        if not isinstance(fields, dict):
            parser.error("Metadata must be a JSON object.")
        if "icon_sha256" in fields:
            parser.error("Use --icon to supply the PNG and its digest together.")
        icon = None
        if args.icon:
            with args.icon.open("rb") as source:
                icon = source.read(524289)
            if (len(icon) < 33 or len(icon) > 524288 or icon[:8] != b"\x89PNG\r\n\x1a\n"
                    or icon[12:16] != b"IHDR" or not all(
                        1 <= int.from_bytes(icon[start:start + 4], "big") <= 1024 for start in (16, 20))):
                parser.error("Invalid PNG icon dimensions or file size.")
            fields["icon_sha256"] = hashlib.sha256(icon).hexdigest()
        if "compatibility_value_ids" in fields:
            ids = fields["compatibility_value_ids"]
            if (not isinstance(ids, list) or len(ids) > 128 or
                    any(type(i) is not int or not 1 <= i <= 4294967295 for i in ids) or len(set(ids)) != len(ids)):
                parser.error("Compatibility values must be distinct positive catalog value IDs.")
            fields["compatibility_value_ids"] = sorted(ids)
        if repo["visibility"] != "public" and (state["repo_public"] or fields.get("repo_public")):
            fields["repo_public"] = 0
        if not args.keep_languages and "language" not in fields:
            module = state["module"]
            with zipfile.ZipFile(path) as archive:
                entries = archive.infolist()
                if len(entries) > 20000 or sum(entry.file_size for entry in entries) > 268435456:
                    parser.error("ZIP exceeds inspection limits.")
                names = archive.namelist()
                if f"{module}/{module}.php" not in names:
                    parser.error("ZIP root does not match the associated module.")
                languages = set()
                for name in names:
                    match = re.fullmatch(re.escape(module) + r"/translations/([a-z]{2})\.php", name)
                    if match and re.search(rb"\$_MODULE\s*\[", archive.read(name)):
                        languages.add(match.group(1))
                    match = re.fullmatch(re.escape(module) + r"/translations/([a-z]{2})(?:-[A-Z]{2})?/[^/]+\.xlf", name)
                    if match and b"<target" in archive.read(name):
                        languages.add(match.group(1))
                # Workspace modules use English for source strings.
                languages.add("en")
            fields["language"] = sorted(languages)
        version = args.tag.removeprefix("v")
        previous = state["release"] or {}
        action = "publish"
        if previous.get("version") == version:
            if previous.get("sha256") != digest:
                parser.error("Different asset already published for this version.")
            action = "metadata"
        fields = {k: v for k, v in fields.items() if (",".join(v) if k == "language" else v) != state.get(k)}
        payload = {**base, "action": action, "revision": state["revision"], "metadata": fields,
                   "request_id": secrets.token_hex(16)}
        note = None
        if action == "publish":
            if catalog_client is not None and not args.compatibility:
                parser.error("Specify the PrestaShop compatibility verified for this release ZIP.")
            if args.compatibility:
                if not re.fullmatch(r"PrestaShop [0-9]+(?:\.(?:[0-9]+|[xX]))*(?:\+|(?: (?:-|/) [0-9]+(?:\.(?:[0-9]+|[xX]))*)*)", args.compatibility):
                    parser.error("Invalid PrestaShop compatibility label.")
                note = args.compatibility
                if args.edition_note:
                    note += ". " + args.edition_note
                if catalog_client is not None:
                    check_shop_compatibility(catalog_client, state["product"], args.compatibility,
                                             state.get("compatibility_feature_id", feature_id), fields.get("compatibility_value_ids"))
            elif args.edition_note:
                note = args.edition_note
            if note:
                if len(note) > 255 or not note.isprintable() or "<" in note:
                    parser.error("Invalid edition note.")
                payload["note"] = note
            payload.update(version=version, sha256=digest, date=release["published_at"][:10])
        print(json.dumps({"product": state["product"], "release": version, "sha256": digest, "fields": fields, "edition_note": note,
                          "shop_locales": state["shop_locales"]}, ensure_ascii=False))
        if args.publish and (action == "publish" or fields):
            result = send(payload, path if action == "publish" else None, icon if "icon_sha256" in fields else None)
            verified = send({**base, "action": "inspect"})
            mismatches = [k for k, v in fields.items() if verified.get(k) != (",".join(v) if k == "language" else v)]
            if mismatches or verified["revision"] != result["revision"] or verified["release"]["sha256"] != digest:
                raise SystemExit("Publication read-back mismatch.")
            if action == "publish" and catalog_client is not None:
                check_shop_compatibility(catalog_client, state["product"], args.compatibility,
                                         verified.get("compatibility_feature_id", feature_id))
            print("Verified publication", verified["release"]["id_release"])


if __name__ == "__main__":
    main()
