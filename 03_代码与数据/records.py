"""Operations shared by offline simulations and the paid agent runner."""
import json
from time import sleep
from uuid import uuid4


def save(path, data):
    temporary = path.with_suffix('.' + uuid4().hex + '.tmp')
    try:
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), 'utf8')
        # Windows can temporarily deny replacement while the dashboard/indexer reads a snapshot.
        for delay in (0, .025, .075, .15, .3):
            if delay:sleep(delay)
            try:
                temporary.replace(path)
                break
            except PermissionError:
                if delay==.3:raise
    finally:
        temporary.unlink(missing_ok=True)


def action(previous, value):
    if previous is None:
        return 'init'
    if previous == value:
        return 'keep'
    return 'raise' if value > previous else 'lower'
