"""Validate recorded shared-workspace evidence with the live probe's rules."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import geometry
import related_controls


def finite_geometry_errors(phases: object) -> list[str]:
    """Reject omitted, null, and non-finite values before geometric comparison."""
    if not isinstance(phases, dict):
        return ['heightSync phases are missing']
    errors: list[str] = []
    for phase in geometry.SHARED_HEIGHT_PHASES:
        snapshot = phases.get(phase)
        if not isinstance(snapshot, dict):
            continue  # shared_height_errors reports the absent required phase.
        heights = snapshot.get('heights')
        geometry_by_page = snapshot.get('geometry')
        for page in ('chat', 'video', 'hanhua'):
            value = heights.get(page) if isinstance(heights, dict) else None
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                errors.append(f'{phase} has a non-finite {page} height')
            page_geometry = geometry_by_page.get(page) if isinstance(geometry_by_page, dict) else None
            for rect_name, fields in (('card', ('y', 'h')), ('action', ('y',))):
                rect = page_geometry.get(rect_name) if isinstance(page_geometry, dict) else None
                for field in fields:
                    value = rect.get(field) if isinstance(rect, dict) else None
                    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                        errors.append(f'{phase} has a non-finite {page} {rect_name}.{field}')
    return errors


def receipt_errors(receipt: object) -> list[str]:
    if not isinstance(receipt, dict):
        return ['receipt root is not an object']
    states = receipt.get('states')
    if not isinstance(states, list):
        return ['receipt states are missing']
    ordinary = next((state for state in states if isinstance(state, dict) and state.get('label') == 'ordinary'), None)
    pages = ordinary.get('pages') if isinstance(ordinary, dict) else None
    hanhua = pages.get('hanhua') if isinstance(pages, dict) else None
    directory = hanhua.get('directoryPicker') if isinstance(hanhua, dict) else None
    errors = related_controls.evidence_errors(receipt.get('related'))
    if not isinstance(directory, dict):
        errors.append('ordinary directory picker evidence is missing')
    else:
        errors.extend(geometry.directory_action_errors(directory))
    for state in states:
        if not isinstance(state, dict) or state.get('label') == 'history':
            continue
        label = state.get('label', '<unnamed>')
        pages = state.get('pages')
        if not isinstance(pages, dict):
            errors.append(f'{label} pages are missing')
        else:
            errors.extend(f'{label}: {error}' for error in geometry.composer_errors(pages, common_vertical=True))
    sync = receipt.get('heightSync')
    phases = sync.get('phases') if isinstance(sync, dict) else None
    finite_errors = finite_geometry_errors(phases)
    errors.extend(finite_errors)
    if isinstance(phases, dict) and not finite_errors:
        errors.extend(geometry.shared_height_errors(phases))
    elif isinstance(phases, dict):
        for phase in geometry.SHARED_HEIGHT_PHASES:
            if phase not in phases:
                errors.append(f'missing persistence phase {phase}')
    return errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--receipt', required=True, type=Path)
    args = parser.parse_args()
    try:
        receipt = json.loads(args.receipt.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as exc:
        print(f'FAIL workspace-receipt {exc}')
        return 1
    errors = receipt_errors(receipt)
    if errors:
        print('FAIL workspace-receipt ' + '; '.join(errors))
        return 1
    print(f'PASS workspace-receipt {args.receipt}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
