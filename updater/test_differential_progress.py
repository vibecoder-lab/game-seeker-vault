#!/usr/bin/env python3
"""Resume test for the differential update (no network, runs in a temp directory)"""

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import differential_progress
from constants import DIFFERENTIAL_PROGRESS_FILE
from differential_progress import clear_progress
from game_data_builder import GameDataBuilder
from kv_helper import KVHelper


def make_game(app_id, no_itad=False):
    deal = {'price': 1, 'regular': 1, 'cut': 0, 'storeLow': 1}
    if no_itad:
        deal['noItadData'] = True
    return {
        'id': app_id, 'itadId': f'itad-{app_id}', 'title': f'Game {app_id}\u2028', 'storeUrl': 'u',
        'imageUrl': 'capsule_616x353', 'movies': [], 'reviewScore': 'Mixed', 'deal': {'JP': deal},
        'genres': [], 'tags': [], 'releaseDate': '-', 'developers': [], 'publishers': [],
        'platforms': [], 'supportedLanguages': []
    }


def run(kv, interrupt_at=None, fail=(), limit=None):
    """Returns (result or None if interrupted, app ids fetched from Steam)"""
    builder = GameDataBuilder(itad_api_key='test')
    fetched = []

    def fetch(app_id, regions=None):
        if len(fetched) == interrupt_at:
            raise KeyboardInterrupt
        fetched.append(app_id)
        if app_id in fail:
            return None
        return {'title': f'Game {app_id}\u2028', 'store_url': 'u', 'genres': [], 'platforms': [],
                'supportedLanguages': [], 'imageUrl': 'capsule_616x353', 'reviewScore': 'Very Positive',
                'prices': {'JP': {'price': 1 if app_id == '5' else 7}}}

    builder.steam_client.get_game_info_from_api = fetch
    builder.itad_client.get_batch_deals = lambda ids, region='JP': (
        {i: {'price': 5, 'regular': 9, 'cut': 44, 'storeLow': 5} for i in ids}, set())
    builder.itad_client.get_game_tags = lambda itad_id: []
    try:
        return builder.rebuild_games_data(regions=['JP'], kv_helper=kv, limit=limit), fetched
    except KeyboardInterrupt:
        return None, fetched


def by_id(result):
    return sorted(result['rebuilt_games'], key=lambda g: g['id'])


def main():
    os.chdir(tempfile.mkdtemp())
    progress_file = Path(DIFFERENTIAL_PROGRESS_FILE)
    kv = KVHelper(use_kv=False)
    # 1-3: ITAD price change, 4-5: compared via Steam (4 changed, 5 unchanged)
    games = [make_game(i, no_itad=i in '45') for i in '12345']
    kv.put_games_data(games)

    expected, fetched = run(kv)
    assert fetched == ['4', '5', '1', '2', '3', '4'], fetched
    clear_progress()

    # Interrupted at every possible point, a resumed run gives the same result
    # and fetches only what is left
    for stop in range(len(fetched)):
        result, first = run(kv, interrupt_at=stop)
        assert result is None
        with open(progress_file, 'a') as f:
            f.write('{"updated": "1", "ga')  # line cut short by a crash
        result, second = run(kv)
        assert first + second == fetched, (stop, first, second)
        assert by_id(result) == by_id(expected)
        assert sorted(result['games_without_itad']) == sorted(expected['games_without_itad'])
        clear_progress()

    # A failed game is retried on the next run
    result, _ = run(kv, fail=('2',))
    assert [f['app_id'] for f in result['failed_games']] == ['2']
    result, second = run(kv)
    assert second == ['2'] and by_id(result) == by_id(expected)

    # --limit neither uses nor touches saved progress
    before = progress_file.read_bytes()
    _, second = run(kv, limit=1)
    assert second == ['1'] and progress_file.read_bytes() == before

    # Progress that is too old, or for other source data, is not reused
    max_age = differential_progress.DIFFERENTIAL_PROGRESS_MAX_AGE_HOURS
    differential_progress.DIFFERENTIAL_PROGRESS_MAX_AGE_HOURS = -1
    assert run(kv)[1] == fetched
    differential_progress.DIFFERENTIAL_PROGRESS_MAX_AGE_HOURS = max_age
    kv.put_games_data(games[:1])
    assert run(kv)[1] == ['1']

    print("All tests PASSED!")


if __name__ == '__main__':
    main()
