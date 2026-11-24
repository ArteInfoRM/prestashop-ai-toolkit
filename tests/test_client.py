# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Arte e Informatica di Loris Modena e C. s.a.s.
"""Offline checks for validation, request construction and credential handling."""

import copy
import importlib.util
import io
import json
import subprocess
import tempfile
import struct
import zlib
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


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root_patch = patch.object(api, "ROOT", Path(self.directory.name))
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)
        self.client = api.LegacyWebserviceClient({
            "base_url": "https://shop.example.com/", "shop_id": 1,
        }, {"api_key": "".join(["X"] * 32)})
        self.before = ('<prestashop><product><id>244</id><reference></reference>'
                       '<price>0.000000</price><quantity>0</quantity>'
                       '<description><language id="1">A &amp; B</language>'
                       '<language id="2">Other language</language></description>'
                       '<position_in_category>46</position_in_category>'
                       '<associations><categories><category><id>2</id></category>'
                       '</categories></associations><date_upd>old</date_upd>'
                       '</product></prestashop>')
        self.after = self.before.replace('<reference></reference>',
                                         '<reference>DEMO-KEYBOARD-244</reference>')
        self.after = self.after.replace('<date_upd>old</date_upd>', '<date_upd>new</date_upd>')
        self.responses = [
            '<prestashop><api><products get="true" put="true"/></api></prestashop>',
            '<prestashop><product><reference format="isReference" maxSize="64"/>'
            '<price/><quantity readOnly="true"/><description/><position_in_category/>'
            '<associations/><date_upd/>'
            '</product></prestashop>',
            '<prestashop><products/></prestashop>', self.before, self.before, self.after,
        ]
        self.client.get = MagicMock(side_effect=self.responses)
        self.client._request = MagicMock(return_value=self.after)

    def update(self, reference="DEMO-KEYBOARD-244"):
        return self.client.set_reference(244, reference, "shop-demo")

    def test_preview_returns_diff_without_attempting_a_write(self):
        self.client.preview = True
        with self.assertRaises(api.PreviewReady) as result:
            self.update()
        self.assertEqual(result.exception.details["changes"], {"reference": ["", "DEMO-KEYBOARD-244"]})
        self.client._request.assert_not_called()
        self.assertFalse(list(api.ROOT.rglob("attempt.json")))

    def test_partial_copy_validates_then_updates_only_selected_fields(self):
        self.client._update_product = MagicMock()
        self.client.set_product_copy(244, 1, long="<p>Example.</p>", site_alias="demo")
        self.client._update_product.assert_called_once_with(244, {"description": "<p>Example.</p>"}, "demo", 1)
        with self.assertRaises(api.ClientError):
            self.client.set_product_copy(244, 1, site_alias="demo")

    def test_doctor_distinguishes_advertised_rights_from_failed_read(self):
        self.client.site_alias = "demo"
        self.client.get.side_effect = [self.responses[0], api.ClientError("Unavailable")]
        result = api.doctor(self.client, "products")
        self.assertEqual(result["advertised_methods"], ["GET", "PUT"])
        self.assertFalse(result["read_verified"])
        self.client._request.assert_not_called()

    def test_update_preserves_translations_and_associations_and_removes_readonly(self):
        snapshot = self.update()
        request = self.client._request.call_args
        self.assertEqual(("PUT", "products", 244), request.args)
        product = api.parse_xml(request.kwargs["body"].decode()).find("product")
        self.assertEqual("DEMO-KEYBOARD-244", product.findtext("reference"))
        self.assertIsNone(product.find("quantity"))
        self.assertEqual("A & B", product.findtext('description/language[@id="1"]'))
        self.assertEqual("Other language", product.findtext('description/language[@id="2"]'))
        self.assertIsNone(product.find("position_in_category"))
        self.assertIsNone(product.find("associations"))
        self.assertEqual(self.before, (snapshot / "before.xml").read_text())
        self.assertEqual(self.after, (snapshot / "after.xml").read_text())
        self.assertEqual("", json.loads((snapshot / "plan.json").read_text())["before"])

    def test_invalid_reference_or_missing_scope_does_not_contact_server(self):
        for reference in ("", "x" * 65, "../bad", "bad\n", "bad<xml>"):
            with self.subTest(reference=reference), self.assertRaises(api.ClientError):
                self.update(reference)
        self.client.get.assert_not_called()
        self.client.shop_id = None
        with self.assertRaises(api.ClientError):
            self.update()
        self.client.get.assert_not_called()

    def test_missing_put_permission_prevents_write(self):
        self.responses[0] = self.responses[0].replace('put="true"', 'put="false"')
        self.client.get.side_effect = self.responses
        with self.assertRaises(api.ClientError):
            self.update()
        self.client._request.assert_not_called()

    def test_reference_collision_prevents_write(self):
        self.responses[2] = '<prestashop><products><product><id>9</id></product></products></prestashop>'
        self.client.get.side_effect = self.responses
        with self.assertRaises(api.ClientError):
            self.update()
        self.client._request.assert_not_called()

    def test_concurrent_change_cancels_write(self):
        self.responses[4] = self.before.replace("0.000000", "10.000000")
        self.client.get.side_effect = self.responses
        with self.assertRaises(api.ClientError):
            self.update()
        self.client._request.assert_not_called()

    def test_write_failure_is_not_retried(self):
        self.client._request.side_effect = api.ClientError("Network failed")
        with self.assertRaisesRegex(api.ClientError, "may have applied"):
            self.update()
        self.assertEqual(1, self.client._request.call_count)

    def test_unrelated_field_change_after_write_is_reported(self):
        self.responses[5] = self.after.replace("0.000000", "10.000000")
        self.client.get.side_effect = self.responses
        with self.assertRaisesRegex(api.ClientError, "other product fields changed"):
            self.update()
        self.assertEqual(1, self.client._request.call_count)

    def test_matching_reference_does_not_write(self):
        self.responses[3] = self.after
        self.client.get.side_effect = self.responses
        self.assertIsNone(self.update())
        self.client._request.assert_not_called()


class MetadataTests(unittest.TestCase):
    def setUp(self):
        ReferenceTests.setUp(self)
        fields = ('<meta_title><language id="1">Old title</language>'
                  '<language id="2">English title</language></meta_title>'
                  '<meta_description><language id="1">Old description</language>'
                  '<language id="2">English description</language></meta_description>'
                  '<link_rewrite><language id="1">existing-url</language></link_rewrite>')
        self.before = self.before.replace('</product>', fields + '</product>')
        self.after = self.before.replace('Old title', 'New title').replace('Old description', 'New description')
        self.responses = [self.responses[0], self.responses[1].replace(
            '</product>', '<meta_title format="isGenericName" maxSize="255"/>'
            '<meta_description format="isGenericName" maxSize="512"/><link_rewrite/></product>'),
            self.before, self.before, self.after]
        self.client.get.side_effect = self.responses

    def test_selected_language_only_changes(self):
        snapshot = self.client.set_metadata(244, 1, 'New title', 'New description', 'shop-demo')
        product = api.parse_xml(self.client._request.call_args.kwargs['body'].decode()).find('product')
        self.assertEqual('New title', product.findtext('meta_title/language[@id="1"]'))
        self.assertEqual('English title', product.findtext('meta_title/language[@id="2"]'))
        self.assertEqual('English description', product.findtext('meta_description/language[@id="2"]'))
        self.assertEqual('existing-url', product.findtext('link_rewrite/language'))
        self.assertEqual('', product.findtext('reference'))
        self.assertEqual(self.after, (snapshot / 'after.xml').read_text())

    def test_invalid_metadata_never_contacts_server(self):
        for value in ('', 'x' * 256, '<script>', 'bad\ntext', ' padded ', '{token}'):
            with self.subTest(value=value), self.assertRaises(api.ClientError):
                self.client.set_metadata(244, 1, value, 'Description', 'shop-demo')
        self.client.get.assert_not_called()

    def test_missing_language_prevents_write(self):
        with self.assertRaises(api.ClientError):
            self.client.set_metadata(244, 9, 'Title', 'Description', 'shop-demo')
        self.client._request.assert_not_called()

    def test_duplicate_language_prevents_write(self):
        self.responses[2] = self.before.replace('English title', 'Duplicate').replace('id="2"', 'id="1"')
        self.client.get.side_effect = self.responses
        with self.assertRaises(api.ClientError):
            self.client.set_metadata(244, 1, 'Title', 'Description', 'shop-demo')
        self.client._request.assert_not_called()

    def test_readonly_metadata_prevents_write(self):
        self.responses[1] = self.responses[1].replace('<meta_title format=', '<meta_title readOnly="true" format=')
        self.client.get.side_effect = self.responses
        with self.assertRaises(api.ClientError):
            self.client.set_metadata(244, 1, 'Title', 'Description', 'shop-demo')
        self.client._request.assert_not_called()

    def test_unrelated_translation_change_is_reported(self):
        self.responses[4] = self.after.replace('English title', 'Unexpected')
        self.client.get.side_effect = self.responses
        with self.assertRaisesRegex(api.ClientError, 'other product fields changed'):
            self.client.set_metadata(244, 1, 'New title', 'New description', 'shop-demo')


class StockTests(unittest.TestCase):
    def setUp(self):
        ReferenceTests.setUp(self)
        self.before = ('<prestashop><stock_available><id>93</id><id_product>244</id_product>'
                       '<id_product_attribute>0</id_product_attribute><id_shop>1</id_shop>'
                       '<id_shop_group>0</id_shop_group><quantity>5</quantity>'
                       '<depends_on_stock>0</depends_on_stock><out_of_stock>2</out_of_stock>'
                       '<location>A1</location></stock_available></prestashop>')
        self.after = self.before.replace('<quantity>5</quantity>', '<quantity>15</quantity>')
        self.schema = ('<prestashop><stock_available><id_product/><id_product_attribute/>'
                       '<id_shop/><id_shop_group/><quantity format="isInt"/>'
                       '<depends_on_stock/><out_of_stock/><location/></stock_available></prestashop>')
        self.responses = [
            '<prestashop><api><products get="true"/><stock_availables get="true" put="true"/></api></prestashop>',
            self.schema,
            '<prestashop><product><id>244</id><associations><combinations/></associations></product></prestashop>',
            '<prestashop><stock_availables><stock_available><id>93</id></stock_available></stock_availables></prestashop>',
            self.before, self.before, self.after,
        ]
        self.client.get.side_effect = self.responses

    def add(self, amount=10):
        return self.client.add_stock(244, amount, 'shop-demo')

    def test_recovery_checks_quantity_shop_and_row_identity(self):
        self.client.site_alias = "shop-demo"
        _, _, snapshot = self.add()
        self.client.get.side_effect = [self.after, self.after.replace("<id_product>244", "<id_product>245")]
        self.assertTrue(api.verify_change(self.client, snapshot.name).startswith("Confirmed"))
        self.assertTrue(api.verify_change(self.client, snapshot.name).startswith("Uncertain"))
        self.client.shop_id = 2
        with self.assertRaisesRegex(api.ClientError, "another site or shop"):
            api.verify_change(self.client, snapshot.name)
        self.client._request.assert_called_once()

    def test_addition_preserves_scope_and_stock_policy(self):
        before, after, snapshot = self.add()
        self.assertEqual((5, 15), (before, after))
        request = self.client._request.call_args
        self.assertEqual(('PUT', 'stock_availables', 93), request.args)
        stock = api.parse_xml(request.kwargs['body'].decode()).find('stock_available')
        self.assertEqual('15', stock.findtext('quantity'))
        self.assertEqual('244', stock.findtext('id_product'))
        self.assertEqual('1', stock.findtext('id_shop'))
        self.assertEqual('2', stock.findtext('out_of_stock'))
        self.assertEqual('A1', stock.findtext('location'))
        self.assertEqual(self.after, (snapshot / 'after.xml').read_text())

    def test_invalid_increment_rejected_without_network(self):
        for amount in (0, -1, True, '10', 2147483648):
            with self.subTest(amount=amount), self.assertRaises(api.ClientError):
                self.add(amount)
        self.client.get.assert_not_called()

    def test_managed_or_shared_or_other_shop_stock_is_rejected(self):
        for field, value in (('depends_on_stock', '1'), ('id_shop_group', '1'), ('id_shop', '2')):
            responses = list(self.responses)
            responses[4] = self.before.replace('<' + field + '>' + ('1' if field == 'id_shop' else '0') + '</' + field + '>',
                                               '<' + field + '>' + value + '</' + field + '>')
            self.client.get.side_effect = responses
            with self.subTest(field=field), self.assertRaises(api.ClientError):
                self.add()
        self.client._request.assert_not_called()

    def test_combination_product_requires_selection(self):
        self.responses[2] = self.responses[2].replace('<combinations/>', '<combinations><combination><id>8</id></combination></combinations>')
        self.client.get.side_effect = self.responses
        with self.assertRaises(api.ClientError):
            self.add()
        self.client._request.assert_not_called()

    def test_concurrent_change_cancels_addition(self):
        self.responses[5] = self.after
        self.client.get.side_effect = self.responses
        with self.assertRaisesRegex(api.ClientError, 'changed during preparation'):
            self.add()
        self.client._request.assert_not_called()

    def test_failed_write_never_retries_addition(self):
        self.client._request.side_effect = api.ClientError('Timeout')
        with self.assertRaisesRegex(api.ClientError, 'may have applied'):
            self.add()
        self.assertEqual(1, self.client._request.call_count)

    def test_overflow_rejected(self):
        self.responses[4] = self.before.replace('<quantity>5</quantity>', '<quantity>2147483647</quantity>')
        self.client.get.side_effect = self.responses
        with self.assertRaises(api.ClientError):
            self.add()
        self.client._request.assert_not_called()

    def test_policy_change_after_write_is_reported(self):
        self.responses[6] = self.after.replace('<out_of_stock>2</out_of_stock>', '<out_of_stock>1</out_of_stock>')
        self.client.get.side_effect = self.responses
        with self.assertRaisesRegex(api.ClientError, 'unrelated stock fields'):
            self.add()


class PriceTests(unittest.TestCase):
    def setUp(self):
        ReferenceTests.setUp(self)
        self.before = self.before.replace('</product>', '<id_tax_rules_group>1</id_tax_rules_group></product>')
        self.after = self.before.replace('0.000000', '100.000000')
        self.responses = [self.responses[0], self.responses[1].replace('<price/>', '<price format="isPrice"/>'),
                          self.before, self.before, self.after]
        self.client.get.side_effect = self.responses

    def test_price_only_update_preserves_tax_and_product_data(self):
        snapshot = self.client.set_price(244, '100', 'shop-demo')
        product = api.parse_xml(self.client._request.call_args.kwargs['body'].decode()).find('product')
        self.assertEqual('100.000000', product.findtext('price'))
        self.assertEqual('', product.findtext('reference'))
        self.assertEqual('A & B', product.findtext('description/language[@id="1"]'))
        self.assertEqual(self.after, (snapshot / 'after.xml').read_text())

    def test_invalid_price_never_contacts_server(self):
        for value in ('-1', 'NaN', 'Infinity', '1e2', '100,00', ' 100', '1.0000001', '1' * 14, 100):
            with self.subTest(value=value), self.assertRaises(api.ClientError):
                self.client.set_price(244, value, 'shop-demo')
        self.client.get.assert_not_called()

    def test_decimal_is_exact(self):
        self.responses[4] = self.before.replace('0.000000', '100.123456')
        self.client.get.side_effect = self.responses
        self.client.set_price(244, '100.123456', 'shop-demo')
        product = api.parse_xml(self.client._request.call_args.kwargs['body'].decode()).find('product')
        self.assertEqual('100.123456', product.findtext('price'))

    def test_tax_rule_change_is_reported(self):
        self.responses[4] = self.after.replace('<id_tax_rules_group>1</id_tax_rules_group>',
                                                '<id_tax_rules_group>2</id_tax_rules_group>')
        self.client.get.side_effect = self.responses
        with self.assertRaisesRegex(api.ClientError, 'other product fields changed'):
            self.client.set_price(244, '100', 'shop-demo')

    def test_matching_price_does_not_write(self):
        self.responses[2] = self.after
        self.client.get.side_effect = self.responses
        self.assertIsNone(self.client.set_price(244, '100', 'shop-demo'))
        self.client._request.assert_not_called()


class ImageTests(unittest.TestCase):
    def setUp(self):
        ReferenceTests.setUp(self)
        def chunk(kind, data):
            return (struct.pack('>I', len(data)) + kind + data
                    + struct.pack('>I', zlib.crc32(kind + data) & 0xffffffff))
        self.png = (b'\x89PNG\r\n\x1a\n'
                    + chunk(b'IHDR', struct.pack('>IIBBBBB', 1, 1, 8, 2, 0, 0, 0))
                    + chunk(b'IDAT', zlib.compress(b'\x00\x00\x00\x00')) + chunk(b'IEND', b''))
        self.path = Path(self.directory.name) / 'source.png'
        self.path.write_bytes(self.png)
        self.before = ('<prestashop><product><id>244</id><reference>KEEP</reference>'
                       '<id_default_image></id_default_image><meta_title>Keep title</meta_title>'
                       '<associations><images/></associations><date_upd>old</date_upd></product></prestashop>')
        self.after = self.before.replace('<images/>', '<images>\n <image><id>9</id></image>\n</images>')
        self.after = self.after.replace('<id_default_image></id_default_image>', '<id_default_image>9</id_default_image>')
        self.responses = [
            '<prestashop><api><products get="true"/><images get="true" post="true"/></api></prestashop>',
            '<prestashop><image_types><products upload_allowed_mimetypes="image/jpeg, image/png"/></image_types></prestashop>',
            self.before, self.before, self.after,
        ]
        self.client.get.side_effect = self.responses
        self.client._request.side_effect = [
            '<prestashop><image><id>9</id></image></prestashop>',
            '<prestashop><image><declination id="9"/></image></prestashop>',
        ]

    def upload(self):
        return self.client.upload_product_image(244, self.path, 'shop-demo')

    def test_single_upload_multipart_and_verification(self):
        image_id, snapshot = self.upload()
        self.assertEqual(9, image_id)
        request = self.client._request.call_args_list[0]
        self.assertEqual(('POST', 'images'), request.args)
        self.assertEqual(244, request.kwargs['image_product_id'])
        self.assertIn(b'name="image"', request.kwargs['body'])
        self.assertIn(self.png, request.kwargs['body'])
        self.assertEqual(self.png, (snapshot / 'source.png').read_bytes())
        self.assertEqual(self.after, (snapshot / 'after.xml').read_text())

    def test_invalid_png_rejected_before_network(self):
        for content in (b'not an image', self.png[:-1], self.png + b'extra', self.png[:25] + b'x' + self.png[26:]):
            self.path.write_bytes(content)
            with self.assertRaises(api.ClientError):
                self.upload()
        self.client.get.assert_not_called()

    def test_missing_permission_prevents_upload(self):
        self.responses[0] = self.responses[0].replace('post="true"', 'post="false"')
        self.client.get.side_effect = self.responses
        with self.assertRaises(api.ClientError):
            self.upload()
        self.client._request.assert_not_called()

    def test_concurrent_change_prevents_upload(self):
        self.responses[3] = self.before.replace('KEEP', 'CHANGED')
        self.client.get.side_effect = self.responses
        with self.assertRaises(api.ClientError):
            self.upload()
        self.client._request.assert_not_called()

    def test_upload_failure_never_retries(self):
        self.client._request.side_effect = api.ClientError('Network failure')
        with self.assertRaisesRegex(api.ClientError, 'may already exist'):
            self.upload()
        self.assertEqual(1, self.client._request.call_count)

    def test_unrelated_metadata_change_reported(self):
        self.responses[4] = self.after.replace('Keep title', 'Changed title')
        self.client.get.side_effect = self.responses
        with self.assertRaisesRegex(api.ClientError, 'Unrelated product fields'):
            self.upload()

    def test_existing_images_and_cover_preserved(self):
        self.before = self.before.replace('<images/>', '<images><image><id>8</id></image></images>')
        self.before = self.before.replace('<id_default_image></id_default_image>', '<id_default_image>8</id_default_image>')
        self.after = self.before.replace('</images>', '<image><id>9</id></image></images>')
        self.responses[2:] = [self.before, self.before, self.after]
        self.client.get.side_effect = self.responses
        self.assertEqual(9, self.upload()[0])

    def test_transport_uses_safe_product_image_route_and_shop(self):
        client = api.LegacyWebserviceClient({'base_url': 'https://shop.example.com/', 'shop_id': 1},
                                           {'api_key': ''.join(['X'] * 32)})
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b'<prestashop/>'
        client.opener = MagicMock()
        client.opener.open.return_value = response
        client._request('POST', 'images', image_product_id=244, body=b'bounded',
                        content_type='multipart/form-data; boundary=' + 'a' * 48)
        request = client.opener.open.call_args.args[0]
        self.assertEqual('/api/images/products/244', urlsplit(request.full_url).path)
        self.assertEqual({'id_shop': ['1']}, parse_qs(urlsplit(request.full_url).query))
        self.assertEqual('POST', request.get_method())
        self.assertIn('multipart/form-data', request.get_header('Content-type'))
        with self.assertRaises(api.ClientError):
            client._request('POST', 'products', record_id=244, body=b'bad')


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
