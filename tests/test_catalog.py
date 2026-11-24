# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Arte e Informatica di Loris Modena e C. s.a.s.
"""Checks for brand creation/association and dated percentage discounts."""
import unittest
from unittest.mock import MagicMock
import test_client

api = test_client.api


class CatalogTests(unittest.TestCase):
    def setUp(self):
        test_client.ReferenceTests.setUp(self)
        self.product = '<prestashop><product><id>244</id><price>100.000000</price></product></prestashop>'
        self.fields = {
            'id_shop_group': '0', 'id_shop': '1', 'id_cart': '0', 'id_product': '244',
            'id_product_attribute': '0', 'id_currency': '0', 'id_country': '0', 'id_group': '0',
            'id_customer': '0', 'id_specific_price_rule': '0', 'price': '-1.000000',
            'from_quantity': '1', 'reduction': '0.200000', 'reduction_tax': '1',
            'reduction_type': 'percentage', 'from': '2026-10-07 00:00:00', 'to': '2026-10-30 23:59:59',
        }
        self.schema = '<prestashop><specific_price>' + ''.join(
            '<' + name + ' required="true"/>' for name in self.fields) + '</specific_price></prestashop>'
        self.after = '<prestashop><specific_price><id>7</id>' + ''.join(
            '<' + name + '>' + value + '</' + name + '>' for name, value in self.fields.items()) + '</specific_price></prestashop>'
        self.responses = [self.product, '<prestashop><specific_prices/></prestashop>',
                          '<prestashop><api><specific_prices get="true" post="true"/></api></prestashop>',
                          self.schema, self.after]
        self.client.get.side_effect = self.responses
        self.client._request = MagicMock(return_value=self.after)

    def discount(self, percent='20', start='2026-10-07 00:00:00', end='2026-10-30 23:59:59'):
        return self.client.create_discount(244, percent, start, end, 'shop-demo')

    def test_specific_price_has_percentage_scope_and_inclusive_end(self):
        identifier, snapshot = self.discount()
        self.assertEqual(7, identifier)
        request = self.client._request.call_args
        self.assertEqual(('POST', 'specific_prices'), request.args)
        entity = api.parse_xml(request.kwargs['body'].decode()).find('specific_price')
        self.assertTrue(api.creation_fields_match(entity, self.fields))
        self.assertEqual('-1.000000', entity.findtext('price'))
        self.assertEqual('0.200000', entity.findtext('reduction'))
        self.assertEqual('1', entity.findtext('id_shop'))
        self.assertEqual('2026-10-30 23:59:59', entity.findtext('to'))
        self.assertEqual(self.after, (snapshot / 'after.xml').read_text())

    def test_invalid_percentage_and_dates_never_contact_server(self):
        for percent in ('0', '-1', '101', 'NaN', '20,5'):
            with self.subTest(percent=percent), self.assertRaises(api.ClientError):
                self.discount(percent)
        for end in ('2026-02-30 23:59:59', '2026-10-01 00:00:00', '2026-10-30\n00:00:00'):
            with self.subTest(end=end), self.assertRaises(api.ClientError):
                self.discount(end=end)
        self.client.get.assert_not_called()

    def test_exact_discount_is_reused(self):
        self.responses[1] = self.after.replace('<specific_price>', '<specific_prices><specific_price>').replace('</specific_price>', '</specific_price></specific_prices>')
        self.client.get.side_effect = self.responses
        self.assertEqual((7, None), self.discount())
        self.client._request.assert_not_called()

    def test_conflicting_discount_prevents_creation(self):
        self.responses[1] = ('<prestashop><specific_prices><specific_price><id>6</id><id_shop>1</id_shop>'
                             '<from>0000-00-00 00:00:00</from><to>0000-00-00 00:00:00</to>'
                             '</specific_price></specific_prices></prestashop>')
        self.client.get.side_effect = self.responses
        with self.assertRaisesRegex(api.ClientError, 'overlapping'):
            self.discount()
        self.client._request.assert_not_called()

    def test_uncertain_creation_is_not_retried(self):
        self.client._request.side_effect = api.ClientError('Timeout')
        with self.assertRaisesRegex(api.ClientError, 'may already exist'):
            self.discount()
        self.assertEqual(1, self.client._request.call_count)

    def test_created_discount_scope_mismatch_is_reported(self):
        self.responses[4] = self.after.replace('<id_shop>1</id_shop>', '<id_shop>0</id_shop>')
        self.client.get.side_effect = self.responses
        with self.assertRaisesRegex(api.ClientError, 'verification failed'):
            self.discount()

    def test_existing_brand_is_reused_and_association_is_targeted(self):
        self.client.get.side_effect = [
            '<prestashop><api><products get="true" put="true"/></api></prestashop>', self.product,
            '<prestashop><manufacturers><manufacturer><id>8</id><name>ASUS</name></manufacturer></manufacturers></prestashop>',
        ]
        self.client._update_product = MagicMock(return_value=None)
        self.assertEqual((8, None), self.client.set_brand(244, 'ASUS', 'shop-demo'))
        self.client._update_product.assert_called_once_with(244, {'id_manufacturer': '8'}, 'shop-demo')
        self.client._request.assert_not_called()

    def test_new_brand_is_created_before_association(self):
        brand = '<prestashop><manufacturer><id>8</id><name>ASUS</name><active>1</active></manufacturer></prestashop>'
        self.client.get.side_effect = [
            '<prestashop><api><products get="true" put="true"/></api></prestashop>', self.product,
            '<prestashop><manufacturers/></prestashop>',
            '<prestashop><api><manufacturers get="true" post="true"/></api></prestashop>',
            '<prestashop><manufacturer><name required="true" maxSize="64"/><active/></manufacturer></prestashop>', brand,
        ]
        self.client._request.return_value = brand
        self.client._update_product = MagicMock(return_value=None)
        self.assertEqual((8, None), self.client.set_brand(244, 'ASUS', 'shop-demo'))
        self.assertEqual(('POST', 'manufacturers'), self.client._request.call_args.args)
        self.client._update_product.assert_called_once_with(244, {'id_manufacturer': '8'}, 'shop-demo')

    def test_brand_product_put_preserves_other_fields(self):
        before = '<prestashop><product><id>244</id><id_manufacturer>0</id_manufacturer><manufacturer_name></manufacturer_name><price>100.000000</price></product></prestashop>'
        after = before.replace('<id_manufacturer>0</id_manufacturer>', '<id_manufacturer>8</id_manufacturer>').replace('<manufacturer_name></manufacturer_name>', '<manufacturer_name>ASUS</manufacturer_name>')
        self.client.get.side_effect = [
            '<prestashop><api><products get="true" put="true"/></api></prestashop>',
            '<prestashop><product><id_manufacturer format="isUnsignedId"/><price/></product></prestashop>',
            before, '<prestashop><manufacturer><id>8</id><name>ASUS</name></manufacturer></prestashop>', before, after,
        ]
        self.client._update_product(244, {'id_manufacturer': '8'}, 'shop-demo')
        entity = api.parse_xml(self.client._request.call_args.kwargs['body'].decode()).find('product')
        self.assertEqual('8', entity.findtext('id_manufacturer'))
        self.assertEqual('100.000000', entity.findtext('price'))

    def test_invalid_brand_never_contacts_server(self):
        for name in ('', '<script>', '../ASUS', 'ASUS\n', 'x' * 65):
            with self.subTest(name=name), self.assertRaises(api.ClientError):
                self.client.set_brand(244, name, 'shop-demo')
        self.client.get.assert_not_called()

    def test_product_copy_validates_both_fragments_before_write(self):
        self.client._update_product = MagicMock()
        self.client.set_product_copy(123, 2, '<p>Short</p>', '<h2>Details</h2>',
                                     'Title', 'Snippet', 'shop-demo')
        args = self.client._update_product.call_args.args
        self.assertEqual((123, 'shop-demo', 2), (args[0], args[2], args[3]))
        self.assertEqual('<h2>Details</h2>', args[1]['description'])
        self.client._update_product.reset_mock()
        with self.assertRaises(api.ClientError):
            self.client.set_product_copy(123, 2, '<p>Short</p>', '<p style="color:red">Long</p>',
                                         'Title', 'Snippet', 'shop-demo')
        self.client._update_product.assert_not_called()

    def test_virtual_draft_supports_merchant_reference_and_rejects_collision(self):
        texts = {k: {'1': 'guide'} for k in ('name', 'link_rewrite', 'description_short', 'description')}
        fields = ('reference', 'active', 'price', 'state', 'type', 'is_virtual', 'product_type',
                  'available_for_order', 'id_category_default', 'id_manufacturer', 'id_tax_rules_group')
        self.client.get.side_effect = [
            '<prestashop><api><products get="true" post="true"/></api></prestashop>',
            '<prestashop><product>' + ''.join('<' + k + '/>' for k in fields) + '</product></prestashop>',
            '<prestashop><products><product id="12"/></products></prestashop>',
        ]
        with self.assertRaisesRegex(api.ClientError, 'Reference already exists'):
            self.client.create_virtual_draft('shop-demo', 'GUIDE-001', texts, [2], 0, 0)
        self.client._request.assert_not_called()
