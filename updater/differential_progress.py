#!/usr/bin/env python3
"""
Progress file for the differential update, so an interrupted run can resume.

One JSON object per line: a header, then one record per finished game. Re-running
the same command picks up where the last run stopped. Progress is only reused when
the source data and regions are identical and the run is recent enough.
"""

import hashlib
import json
import logging
import os
import time
from pathlib import Path
from constants import DIFFERENTIAL_PROGRESS_FILE, DIFFERENTIAL_PROGRESS_MAX_AGE_HOURS

logger = logging.getLogger(__name__)


def _fingerprint(existing_games, regions):
    payload = json.dumps([regions, existing_games], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()


class DifferentialProgress:
    """compared: {app_id: needs_update} (Phase 1.5), updated: {app_id: game} (Phase 2)"""

    def __init__(self, existing_games, regions, path=None, enabled=True):
        self.path = Path(path or DIFFERENTIAL_PROGRESS_FILE)
        self.compared = {}
        self.updated = {}
        self._file = None
        if not enabled:
            return

        header = {'fingerprint': _fingerprint(existing_games, regions), 'started': time.time()}
        if self.path.exists():
            header = self._load(header)

        # Rewrite before appending: drops a line cut short by a crash
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.path.with_suffix('.tmp')
        with open(tmp_path, 'w', encoding='utf-8') as f:
            self._write(f, header)
            for app_id, needs_update in self.compared.items():
                self._write(f, {'compared': app_id, 'needs_update': needs_update})
            for app_id, game in self.updated.items():
                self._write(f, {'updated': app_id, 'game': game})
        os.replace(tmp_path, self.path)
        self._file = open(self.path, 'a', encoding='utf-8')

    def _load(self, new_header):
        """Load reusable records. Returns the header to keep."""
        with open(self.path, 'r', encoding='utf-8', errors='replace') as f:
            lines = f.read().splitlines()
        try:
            header = json.loads(lines[0])
            same_source = header['fingerprint'] == new_header['fingerprint']
            age_hours = (time.time() - header['started']) / 3600
        except (IndexError, KeyError, TypeError, ValueError):
            logger.warning("Progress file is unreadable, starting from the beginning")
            return new_header

        if not same_source:
            logger.info("Saved progress is for different source data or regions, starting from the beginning")
            return new_header
        if age_hours > DIFFERENTIAL_PROGRESS_MAX_AGE_HOURS:
            logger.info(f"Saved progress is {age_hours:.0f} hours old, starting from the beginning")
            return new_header

        for line in lines[1:]:
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if 'compared' in record:
                self.compared[record['compared']] = record['needs_update']
            elif 'updated' in record:
                self.updated[record['updated']] = record['game']
        logger.info(f"Resuming: {len(self.compared)} comparisons and {len(self.updated)} updated games loaded from {self.path}")
        return header

    @staticmethod
    def _write(f, record):
        # splitlines() also splits on U+2028 etc., so keep the output ASCII
        f.write(json.dumps(record) + '\n')

    def _append(self, record):
        if self._file:
            self._write(self._file, record)
            self._file.flush()

    def save_compared(self, app_id, needs_update):
        self._append({'compared': app_id, 'needs_update': needs_update})

    def save_updated(self, app_id, game):
        self._append({'updated': app_id, 'game': game})

    def close(self):
        if self._file:
            self._file.close()
            self._file = None


def clear_progress(path=None):
    """Delete the progress file. Call only after the results have been saved."""
    path = Path(path or DIFFERENTIAL_PROGRESS_FILE)
    if path.exists():
        path.unlink()
        logger.info(f"Deleted progress file: {path}")
