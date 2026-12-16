import json
import unittest
from unittest.mock import patch

from catalog import ROOT, rows

PUBLIC_CATALOG = ROOT / 'experiment_app/assets/restaurants.json'


class CatalogTest(unittest.TestCase):
    def test_catalog_and_dish_labels_have_matching_ids(self):
        with patch('catalog.CATALOG', PUBLIC_CATALOG):
            items = rows()
        labels = json.loads((ROOT / 'data/dish_class_v1/dish_class.json').read_text(encoding='utf-8'))['labels']
        self.assertEqual(len(items), 379)
        self.assertEqual({item['id'] for item in items}, set(labels))
        self.assertEqual(len({(item['restaurant_id'], item['menu_id']) for item in items}), len(items))

    def test_distributable_catalog_excludes_raw_review_fields(self):
        data = json.loads(PUBLIC_CATALOG.read_text(encoding='utf-8'))
        for section in ('restaurants', 'candidates_pending_verification'):
            for store in data[section]:
                self.assertNotIn('review_data', store)
                for menu in store['menus']:
                    self.assertNotIn('provenance', menu['food_attributes'])


if __name__ == '__main__':
    unittest.main()
