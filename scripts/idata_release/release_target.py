"""Interactive release naming and transactional artifact publication."""

from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO


class ReleaseCancelled(Exception):
    """The user declined a release or closed its input."""


@dataclass(frozen=True)
class ReleaseTarget:
    directory: Path
    name: str
    versioned: bool


def schematic_revision(schematic: Path) -> str:
    """Read only the root schematic's title_block/rev S-expression."""
    stack: list[str | None] = []
    tokens = re.finditer(r';[^\n]*|"(?:\\.|[^"\\])*"|[()]|[^\s()";]+',
                         schematic.read_text(encoding="utf-8"))
    for match in tokens:
        token = match.group()
        if token.startswith(';'):
            continue
        if token == '(':
            stack.append(None)
        elif token == ')':
            if not stack:
                raise ValueError(f"Invalid schematic: {schematic}")
            stack.pop()
        elif stack and stack[-1] is None:
            stack[-1] = token
        elif stack == ['kicad_sch', 'title_block', 'rev']:
            if not token.startswith('"'):
                raise ValueError(f"Invalid title block revision: {schematic}")
            return json.loads(token).strip()
    if stack:
        raise ValueError(f"Invalid schematic: {schematic}")
    return ''


def _read_answer(prompt: str, input_stream: TextIO, output_stream: TextIO,
                 *, initial: str | None = None) -> str:
    # Readline prefill is for the real terminal only. Redirected streams retain
    # ordinary line-based input and display the suggestion as a default.
    if (initial is not None and input_stream is sys.stdin
            and output_stream is sys.stdout and input_stream.isatty()):
        try:
            import readline
        except ImportError:
            pass
        else:
            readline.set_startup_hook(lambda: readline.insert_text(initial))
            try:
                return input(prompt)
            except EOFError as exc:
                raise ReleaseCancelled from exc
            finally:
                readline.set_startup_hook(None)
    suffix = f"[{initial}] " if initial is not None else ''
    print(prompt + suffix, end='', file=output_stream, flush=True)
    answer = input_stream.readline()
    if answer == '':
        raise ReleaseCancelled
    return answer.rstrip('\r\n')


def _confirm(prompt: str, input_stream: TextIO, output_stream: TextIO) -> None:
    if _read_answer(prompt + ' [y/N] ', input_stream, output_stream).strip().lower() not in ('y', 'yes'):
        raise ReleaseCancelled


def choose_release_target(project: Path, schematic: Path, *, input_stream: TextIO,
                          output_stream: TextIO) -> ReleaseTarget:
    """Choose legacy outputs or a sibling directory named from a revision."""
    while True:
        mode = _read_answer(
            'Release mode: [1] Versioned release (default), [2] Project name: ',
            input_stream, output_stream,
        ).strip()
        if mode in ('', '1', '2'):
            break
        print('Please choose 1 or 2.', file=output_stream)
    if mode == '2':
        return ReleaseTarget(project, project.name, False)

    revision = schematic_revision(schematic)
    prefix = project.name + '_'
    suggested = prefix + revision
    while True:
        name = _read_answer('Release name: ', input_stream, output_stream,
                            initial=suggested)
        name = name or suggested
        version = name[len(prefix):] if name.startswith(prefix) else ''
        if (not version.strip() or name != name.strip() or not name.startswith(prefix)
                or any(c in name for c in '/\\')
                or any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in name)):
            print(f'Invalid release name. Use {prefix}<version> without path separators '
                  'or control characters.', file=output_stream)
            continue
        break
    if revision and version != revision:
        _confirm(f'Warning: release version {version!r} differs from schematic rev '
                 f'{revision!r}. Continue?', input_stream, output_stream)
    target = project.parent / name
    if target.is_symlink() or (target.exists() and not target.is_dir()):
        raise ValueError(f'Release destination must be a directory, not a symlink: {target}')
    print(f'Release destination: {target}', file=output_stream)
    if target.exists():
        _confirm(f'Replace DOC, PRODUCTION and {name}.zip in {target}?',
                 input_stream, output_stream)
    return ReleaseTarget(target, name, True)


def publish_release(staging: Path, target: ReleaseTarget) -> None:
    """Replace just the three owned outputs, restoring old outputs on failure."""
    destination = target.directory
    if destination.is_symlink() or (destination.exists() and not destination.is_dir()):
        raise ValueError(f'Invalid release destination: {destination}')
    existed = destination.exists()
    backup = Path(tempfile.mkdtemp(prefix='.idata_release_backup_', dir=destination.parent))
    # A distinct name also makes the backup's purpose obvious during recovery.
    backup = backup / 'backup'
    saved: list[str] = []
    installed: list[str] = []
    try:
        backup.mkdir()
        destination.mkdir(exist_ok=True)
        for name in ('DOC', 'PRODUCTION', target.name + '.zip'):
            current = destination / name
            if current.exists() or current.is_symlink():
                current.replace(backup / name)
                saved.append(name)
            (staging / name).replace(current)
            installed.append(name)
    except (OSError, KeyboardInterrupt) as exc:
        try:
            for name in reversed(installed):
                (destination / name).replace(staging / name)
            for name in reversed(saved):
                (backup / name).replace(destination / name)
            if not existed and destination.exists():
                destination.rmdir()
        except OSError as restore_error:
            raise OSError(f'{exc}; restoration failed: {restore_error}. '
                          f'Previous outputs remain in {backup}') from restore_error
        if backup.exists():
            backup.rmdir()
        backup.parent.rmdir()
        raise
    else:
        shutil.rmtree(backup.parent)
