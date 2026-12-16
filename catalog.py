"""Read the single catalog shared by the web app and recommendation engine."""
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CATALOG = Path(os.environ.get('ONEULEUN_CATALOG', str(ROOT / 'experiment_app/assets/restaurants.json'))).expanduser()


def rows():
    data = json.loads(CATALOG.read_text(encoding='utf-8'))
    result = []
    for section in ('restaurants', 'candidates_pending_verification'):
        for restaurant in data[section]:
            for menu in restaurant.get('menus', []):
                attrs = menu['food_attributes']
                taste, nutrition = attrs['taste'], attrs['nutrition']
                broth = next((x[6:] for x in attrs['texture'] if x.startswith('broth:')), 'unknown')
                tags = ','.join(x for x in attrs['texture'] if not x.startswith('broth:'))
                taste_str = ''.join(str(taste[k]) if taste[k] is not None else 'x'
                                    for k in ('sweet', 'sour', 'bitter', 'spicy', 'umami', 'salt', 'fatty'))
                nutrition_str = ''.join({'low': 'L', 'med': 'M', 'high': 'H', None: '?'}[nutrition[k]]
                                        for k in ('kcal', 'carb', 'protein', 'fat'))
                row_id = f'{len(result) + 1:03}'
                line = '|'.join((row_id, menu['name'], restaurant['category'], str(menu.get('price_krw') or '?'),
                                 attrs['food_type'], str(attrs['temp'] or '?'), broth, taste_str, nutrition_str, tags))
                result.append({'id': row_id, 'restaurant_id': restaurant['id'], 'restaurant_name': restaurant['name'],
                               'menu_id': menu['id'], 'menu_name': menu['name'], 'section': section,
                               'price_krw': menu.get('price_krw'), 'attributes': attrs, 'line': line})
    return result
