"""Create the distributable catalog without raw review text or reviewer details."""
import argparse
import json
from pathlib import Path


def make_catalog(source):
    metadata = source['metadata']
    result = {'metadata': {key: metadata[key] for key in (
        'allowed_categories', 'research_date', 'price_source', 'prices_are_live', 'distance_update') if key in metadata}}
    for section in ('restaurants', 'candidates_pending_verification'):
        result[section] = []
        for restaurant in source[section]:
            public = {key: restaurant[key] for key in (
                'id', 'name', 'category', 'address', 'straight_line_distance_m') if key in restaurant}
            delivery = restaurant.get('delivery') or {}
            public['delivery'] = {key: delivery[key] for key in (
                'listed_as_available', 'can_deliver_to_reference_address') if key in delivery}
            public['menus'] = []
            for menu in restaurant.get('menus', []):
                item = {key: menu[key] for key in ('id', 'name', 'description', 'price_krw') if key in menu}
                attributes = menu['food_attributes']
                item['food_attributes'] = {key: attributes[key] for key in (
                    'taste', 'texture', 'temp', 'nutrition', 'food_type')}
                public['menus'].append(item)
            result[section].append(public)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    source = json.loads(args.source.read_text(encoding='utf-8'))
    args.destination.write_text(json.dumps(make_catalog(source), ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
