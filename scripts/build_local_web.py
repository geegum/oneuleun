"""Build a local web app with an existing catalog without committing that catalog."""
import argparse
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / 'experiment_app'


def menu_order(data):
    return [(section, store['id'], menu['id'])
            for section in ('restaurants', 'candidates_pending_verification')
            for store in data[section] for menu in store.get('menus', [])]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('catalog', type=Path, help='Existing private restaurants.json')
    parser.add_argument('--offline', action='store_true', help='Use only cached Flutter packages')
    args = parser.parse_args()
    public = json.loads((APP / 'assets/restaurants.json').read_text(encoding='utf-8'))
    private = json.loads(args.catalog.read_text(encoding='utf-8'))
    if menu_order(public) != menu_order(private):
        raise SystemExit('메뉴 ID 또는 순서가 공개 카탈로그와 다릅니다. GNN 및 음식 분류 데이터를 먼저 확인해 주세요.')
    output = APP / 'build/local-web'
    with tempfile.TemporaryDirectory(prefix='oneuleun-local-web-') as tmp:
        app = Path(tmp) / 'app'
        app.mkdir()
        for name in ('pubspec.yaml', 'pubspec.lock'):
            shutil.copy2(APP / name, app / name)
        for name in ('lib', 'web'):
            shutil.copytree(APP / name, app / name)
        (app / 'assets').mkdir()
        shutil.copy2(args.catalog, app / 'assets/restaurants.json')
        get_command = ['flutter', 'pub', 'get'] + (['--offline'] if args.offline else [])
        subprocess.run(get_command, cwd=app, check=True)
        subprocess.run(['flutter', 'build', 'web', '--no-pub', '--output', str(output)], cwd=app, check=True)
    print(f'Local web build: {output}')


if __name__ == '__main__':
    main()
