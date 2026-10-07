# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Arte e Informatica di Loris Modena e C. s.a.s.
"""Offline checks for validation, request construction and credential handling."""

import copy
import importlib.util
import io
import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]


def module(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / (name + ".py"))
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


api = module("ps_api")
scanner = module("check_secrets")


class ClientTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads((ROOT / "config" / "shops.example.json").read_text())
        self.site = self.data["sites"]["shop-demo"]
        self.credential = {"api_key": "".join(["X"] * 32)}

    def load(self, data):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            return api.load_config(path)

    def test_example_loads_with_multiple_sites_and_profiles(self):
        loaded = self.load(self.data)
        self.assertEqual(2, len(loaded["sites"]))
        self.assertEqual(2, len(loaded["sites"]["shop-demo"]["credentials"]))

    def test_invalid_configuration_fails_without_echoing_input(self):
        changes = [
            ("base_url", "https://" + "secret:password@example.com/"),
            ("environment", ["production"]),
            ("shop_id", True),
            ("shop_id", -1),
            ("prestashop_version", "10.0"),
            ("api_type", "admin_api"),
        ]
        for field, value in changes:
            with self.subTest(field=field):
                data = copy.deepcopy(self.data)
                data["sites"]["shop-demo"][field] = value
                with self.assertRaises(api.ClientError) as error:
                    self.load(data)
                self.assertNotIn("password", str(error.exception))

    def test_duplicate_and_unknown_fields_are_rejected(self):
        with self.assertRaises(api.ClientError):
            json.loads('{"sites": {}, "sites": {}}', object_pairs_hook=api.unique_object)
        self.site["unknown"] = True
        with self.assertRaises(api.ClientError):
            self.load(self.data)

    def test_unsafe_urls_are_rejected(self):
        for url in ("http://shop.example.com/", "https://shop.example.com/api/",
                    "https://shop.example.com/../", "https://shop.example.com/?key=secret",
                    "https://shop.example.com/#fragment", "https://shop.example.com:99999/",
                    "https://shop.example.com/%2e%2e/", "https://shop.example.com/\n"):
            with self.subTest(url=url), self.assertRaises(api.ClientError):
                api.valid_url(url)

    def test_placeholder_cannot_connect(self):
        with self.assertRaises(api.ClientError):
            api.LegacyWebserviceClient(self.site, self.site["credentials"]["read"])

    def args(self, *extra):
        return api.make_parser().parse_args([
            "get", "products", "--site", "shop-demo", "--credential", "read", *extra])

    def test_bounded_pagination_and_filter_encoding(self):
        params = api.query_parameters(self.args(
            "--filter", "id=[12|18]", "--display", "[id,reference]", "--offset", "20"))
        self.assertEqual("20,20", params["limit"])
        self.assertEqual("[id_ASC]", params["sort"])
        self.assertEqual("[12|18]", params["filter[id]"])

    def test_invalid_queries_fail_before_network(self):
        cases = (("--limit", "101"), ("--offset", "-1"), ("--id", "0"),
                 ("--filter", "id=1&ws_key=secret"),
                 ("--filter", "id=1", "--filter", "id=2"),
                 ("--display", "[id];DROP"), ("--schema", "blank", "--id", "1"),
                 ("--schema", "blank", "--format", "JSON"),
                 ("--id", "1", "--filter", "id=2"))
        for case in cases:
            with self.subTest(case=case), self.assertRaises(api.ClientError):
                api.query_parameters(self.args(*case))

    def test_traversal_resource_is_rejected(self):
        args = self.args()
        args.resource = "../admin"
        with self.assertRaises(api.ClientError):
            api.query_parameters(args)

    def mock_client(self, body=b"<prestashop><api/></prestashop>"):
        client = api.LegacyWebserviceClient(self.site, self.credential)
        response = MagicMock()
        response.read.return_value = body
        client.opener = MagicMock()
        client.opener.open.return_value.__enter__.return_value = response
        return client

    def test_authenticated_get_preserves_subdirectory_and_scope(self):
        self.site["base_url"] = "https://shop.example.com/prestashop/"
        self.site["shop_id"] = 2
        client = self.mock_client()
        client.get("products", params={"filter[id]": "[12|18]", "limit": "0,20"})
        request = client.opener.open.call_args.args[0]
        url = urlsplit(request.full_url)
        self.assertEqual("/prestashop/api/products", url.path)
        self.assertEqual(["2"], parse_qs(url.query)["id_shop"])
        self.assertNotIn(self.credential["api_key"], request.full_url)
        self.assertEqual("GET", request.method)
        self.assertEqual(client.authorization, request.get_header("Authorization"))
        self.assertEqual(30, client.opener.open.call_args.kwargs["timeout"])

    def test_http_and_network_errors_omit_remote_secrets(self):
        for error in (HTTPError("https://secret/", 403, "secret", {}, io.BytesIO(b"secret")),
                      URLError("secret")):
            with self.subTest(error=type(error).__name__):
                client = self.mock_client()
                client.opener.open.side_effect = error
                with self.assertRaises(api.ClientError) as caught:
                    client.get()
                self.assertNotIn("secret", str(caught.exception))

    def test_oversized_response_is_rejected(self):
        client = self.mock_client(b"x" * (api.MAX_RESPONSE_BYTES + 1))
        with self.assertRaises(api.ClientError):
            client.get()

    def test_echoed_credentials_are_redacted(self):
        client = self.mock_client()
        response = client.opener.open.return_value.__enter__.return_value
        response.read.return_value = (client.key + client.authorization).encode()
        output = client.get()
        self.assertNotIn(client.key, output)
        self.assertNotIn(client.authorization[6:], output)

    def test_control_characters_and_unexpected_xml_are_rejected(self):
        with self.assertRaises(api.ClientError):
            self.mock_client(b"\x1b[31m").get()
        for response in ("<html/>", '<!DOCTYPE prestashop [<!ENTITY x "secret">]><prestashop/>',
                         "not xml"):
            with self.subTest(response=response), self.assertRaises(api.ClientError):
                api.parse_xml(response)

    def test_redirects_are_not_followed(self):
        self.assertIsNone(api.NoRedirect().redirect_request(None, None, 302, "", {}, "https://other/"))

    def test_init_does_not_overwrite_and_restricts_posix_permissions(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "local" / "shops.json"
            with patch.object(api, "CONFIG", config), redirect_stdout(io.StringIO()):
                api.initialize()
                initial = config.read_bytes()
                with self.assertRaises(api.ClientError):
                    api.initialize()
                self.assertEqual(initial, config.read_bytes())
                if sys_platform_is_posix():
                    self.assertEqual(0o600, config.stat().st_mode & 0o777)
                    self.assertEqual(0o700, config.parent.stat().st_mode & 0o777)

    def test_site_listing_contains_no_keys_or_urls(self):
        self.site["credentials"]["read"] = self.credential
        output = io.StringIO()
        with patch.object(api, "load_config", return_value=self.data), redirect_stdout(output):
            self.assertEqual(0, api.main(["sites"]))
        self.assertIn("shop-demo", output.getvalue())
        self.assertNotIn(self.credential["api_key"], output.getvalue())
        self.assertNotIn("https://", output.getvalue())

    def test_check_does_not_print_response(self):
        output = io.StringIO()
        with patch.object(api, "load_config", return_value=self.data), patch.object(
                api, "LegacyWebserviceClient") as client, redirect_stdout(output):
            client.return_value.get.return_value = "<prestashop><api><secret/></api></prestashop>"
            self.assertEqual(0, api.main(["check", "--site", "shop-demo", "--credential", "read"]))
        self.assertNotIn("secret", output.getvalue())


def sys_platform_is_posix():
    import os
    return os.name == "posix"


class ScannerTests(unittest.TestCase):
    def test_real_literal_key_is_detected_without_disclosure(self):
        content = json.dumps({"api_key": "".join(["X"] * 32)}).encode()
        reasons = scanner.inspect_content("config.json", content)
        self.assertTrue(reasons)
        self.assertNotIn("X" * 32, str(reasons))

    def test_placeholder_is_allowed(self):
        content = (ROOT / "config" / "shops.example.json").read_bytes()
        self.assertEqual([], scanner.inspect_content("config/shops.example.json", content))

    def test_local_paths_are_blocked_even_with_innocent_content(self):
        for path in ("local/shops.json", ".env", "secret.key", "shops.local.json"):
            with self.subTest(path=path):
                self.assertTrue(scanner.inspect_content(path, b"{}"))

    def test_encoded_authorization_and_url_credentials_are_detected(self):
        encoded = b"Authorization: Basic " + b"X" * 44
        url = b"https://" + b"user:secret@shop.example.com/"
        self.assertTrue(scanner.inspect_content("example.txt", encoded))
        self.assertTrue(scanner.inspect_content("example.txt", url))

    def test_staged_scan_uses_index_and_blocks_forced_local_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            file = root / "configuration.json"
            file.write_text(json.dumps({"api_key": "".join(["X"] * 32)}))
            subprocess.run(["git", "-C", str(root), "add", "configuration.json"], check=True)
            file.write_text("{}")
            errors = io.StringIO()
            with patch.object(scanner, "ROOT", root), redirect_stderr(errors):
                self.assertEqual(1, scanner.main(["--staged"]))
            self.assertNotIn("X" * 32, errors.getvalue())
            subprocess.run(["git", "-C", str(root), "add", "configuration.json"], check=True)
            (root / "local").mkdir()
            (root / "local" / "shops.json").write_text("{}")
            (root / ".gitignore").write_text("/local/\n")
            subprocess.run(["git", "-C", str(root), "add", "-f", "local/shops.json"], check=True)
            with patch.object(scanner, "ROOT", root), redirect_stderr(io.StringIO()):
                self.assertEqual(1, scanner.main(["--staged"]))


if __name__ == "__main__":
    unittest.main()
