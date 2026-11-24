# SPDX-License-Identifier: MIT
"""Offline XML round trips for shop-scoped catalog operations."""
import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from xml.etree import ElementTree as ET

from test_client import api


class Store:
    def __init__(self, resource, synopsis, before=""):
        self.shop_id = 1
        self.resource = resource
        self.tag = "product" if resource == "products" else api.CATALOG_ENTITIES[resource][0]
        self.synopsis = "<{0}>{1}</{0}>".format(self.tag, synopsis)
        self.record = ET.fromstring(before) if before else None
        self.writes = []
        self.refs = {}

    def get(self, resource="", record_id=None, params=None):
        if not resource:
            data = '<api><' + self.resource + ' get="true" put="true" post="true"/></api>'
        elif resource != self.resource:
            data = self.refs[(resource, record_id)]
        elif params and "schema" in params:
            data = self.synopsis
        elif record_id is None:
            data = "<" + resource + "/>"
        else:
            data = ET.tostring(self.record, encoding="unicode")
        return "<prestashop>" + data + "</prestashop>"

    def _request(self, method, resource, record_id=None, body=None):
        sent = ET.fromstring(body)[0]
        self.writes.append(copy.deepcopy(sent))
        if method == "POST":
            self.record = sent
            ET.SubElement(self.record, "id").text = "77"
        else:
            for item in sent:
                if item.tag == "associations":
                    for group in item:
                        parent = self.record.find("associations")
                        existing = parent.find(group.tag)
                        if existing is not None:
                            parent.remove(existing)
                        parent.append(group)
                else:
                    self.record.remove(self.record.find(item.tag))
                    self.record.append(item)
        return self.get(resource, 77)


class CatalogEntitiesTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.enter = patch.object(api, "ROOT", Path(temp.name))
        self.enter.start()
        self.addCleanup(self.enter.stop)

    def test_category_rename_preserves_second_language_and_omits_associations(self):
        store = Store("categories", '<name><language id="1"/><language id="2"/></name><id_parent/><is_root_category/><associations/>',
                      '<category><id>77</id><name><language id="1">Old</language><language id="2">Autre</language></name>'
                      '<id_parent>2</id_parent><is_root_category>0</is_root_category><associations><products/></associations></category>')
        self.assertEqual(api.catalog_write(store, "demo", "categories", {"name": {"1": "New"}}, 77), 77)
        self.assertIsNone(store.writes[0].find("associations"))
        self.assertEqual(store.record.findtext('name/language[@id="2"]'), "Autre")

    def test_supplier_creation_roundtrip(self):
        store = Store("suppliers", '<name required="true" maxSize="64"/><active/>')
        self.assertEqual(api.catalog_write(store, "demo", "suppliers", {"name": "Example", "active": False}), 77)
        self.assertEqual(store.record.findtext("active"), "0")

    def test_feature_and_option_records_roundtrip(self):
        for resource, changes in [
            ("product_features", {"name": {"1": "Material"}}),
            ("product_feature_values", {"id_feature": 4, "value": {"1": "Cotton"}}),
            ("product_options", {"name": {"1": "Size"}, "public_name": {"1": "Size"}, "group_type": "select"}),
            ("product_option_values", {"id_attribute_group": 4, "name": {"1": "Large"}}),
        ]:
            with self.subTest(resource=resource):
                syn = ''.join('<{0}>{1}</{0}>'.format(k, '<language id="1"/>' if isinstance(v, dict) else '')
                              for k, v in changes.items())
                store = Store(resource, syn)
                store.refs.update({("product_features", 4): "<product_feature><id>4</id></product_feature>",
                                   ("product_options", 4): "<product_option><id>4</id></product_option>"})
                self.assertEqual(api.catalog_write(store, "demo", resource, changes), 77)

    def test_combination_rejects_two_values_in_same_group(self):
        store = Store("combinations", '<id_product required="true"/><minimal_quantity required="true"/><associations><product_option_values/></associations>')
        store.refs["products", 5] = "<product><id>5</id></product>"
        for n in (7, 8):
            store.refs["product_option_values", n] = '<product_option_value><id>%d</id><id_attribute_group>2</id_attribute_group></product_option_value>' % n
        with self.assertRaisesRegex(api.ClientError, "one value per"):
            api.catalog_write(store, "demo", "combinations", {"id_product": 5, "minimal_quantity": 1, "option_values": [7, 8]})
        self.assertFalse(store.writes)

    def test_add_category_keeps_other_ids_and_skips_repeat(self):
        schema = '<id_category_default/><associations><categories/></associations>'
        store = Store("products", schema, '<product><id>77</id><id_category_default>2</id_category_default><associations>'
                      '<categories><category><id>2</id></category></categories><images><image><id>9</id></image></images></associations></product>')
        store.refs["categories", 7] = "<category><id>7</id></category>"
        store.preview = True
        with self.assertRaises(api.PreviewReady) as result:
            api.catalog_associate(store, "demo", 77, "category", {"category_id": 7})
        self.assertFalse(result.exception.details["applicable"])
        self.assertEqual(result.exception.details["visible"], [{"id": "2"}])
        self.assertFalse(store.writes)
        store.preview = False
        for _ in range(2):
            api.catalog_associate(store, "demo", 77, "category", {"category_id": 7, "complete_view_confirmed": True})
        self.assertEqual(len(store.writes), 1)
        self.assertIsNone(store.writes[0].find("associations/images"))
        self.assertEqual([n.text for n in store.record.findall("associations/categories/category/id")], ["2", "7"])

    def test_missing_complete_view_prevents_product_write(self):
        client = MagicMock(shop_id=1)
        with self.assertRaises(api.ClientError):
            api.catalog_associate(client, "demo", 77, "feature", {"value_id": 1, "complete_view_confirmed": False})
        client.get.assert_not_called()

    def test_first_feature_assignment_and_repeat(self):
        store = Store("products", '<associations><product_features/></associations>',
                      '<product><id>77</id><associations><images/></associations></product>')
        store.refs["product_features", 3] = "<product_feature><id>3</id></product_feature>"
        store.refs["product_feature_values", 8] = (
            "<product_feature_value><id>8</id><id_feature>3</id_feature><custom>0</custom></product_feature_value>")
        for _ in range(2):
            api.catalog_associate(store, "demo", 77, "feature", {"value_id": 8, "complete_view_confirmed": True})
        self.assertEqual(len(store.writes), 1)
        self.assertEqual(store.record.findtext("associations/product_features/product_feature/id_feature_value"), "8")

    def test_supplier_link_checks_combination_owner(self):
        store = Store("product_suppliers", "<id_product/><id_supplier/><id_product_attribute/>")
        store.refs["products", 77] = "<product><id>77</id></product>"
        store.refs["suppliers", 2] = "<supplier><id>2</id></supplier>"
        store.refs["combinations", 5] = "<combination><id>5</id><id_product>82</id_product></combination>"
        with self.assertRaisesRegex(api.ClientError, "another product"):
            api.catalog_associate(store, "demo", 77, "supplier", {"id_supplier": 2, "id_product_attribute": 5})
        self.assertFalse(store.writes)
        self.assertEqual(api.catalog_associate(store, "demo", 77, "supplier", {"id_supplier": 2}), 77)

    def test_combination_creation_keeps_price_impact_and_option_ids(self):
        store = Store("combinations", "<id_product/><minimal_quantity/><price/><associations><product_option_values/></associations>")
        store.refs["products", 5] = "<product><id>5</id><type>simple</type><is_virtual>0</is_virtual></product>"
        store.refs["product_option_values", 7] = (
            "<product_option_value><id>7</id><id_attribute_group>2</id_attribute_group></product_option_value>")
        api.catalog_write(store, "demo", "combinations",
                          {"id_product": 5, "minimal_quantity": 1, "price": "-1.25", "option_values": [7]})
        self.assertEqual(store.record.findtext("price"), "-1.250000")
        self.assertEqual(store.record.findtext("associations/product_option_values/product_option_value/id"), "7")

    def test_physical_product_flags(self):
        fields = ("reference", "active", "price", "state", "type", "is_virtual", "product_type", "available_for_order",
                  "id_category_default", "id_manufacturer", "id_tax_rules_group")
        store = Store("products", "".join("<%s/>" % f for f in fields))
        texts = {k: {"1": "guide"} for k in ("name", "link_rewrite", "description_short", "description")}
        api.LegacyWebserviceClient.create_product_draft(store, "demo", "ITEM-1", texts, [2], 0, 0, physical=True)
        self.assertEqual([store.record.findtext(k) for k in ("type", "product_type", "is_virtual", "active")],
                         ["simple", "standard", "0", "0"])
