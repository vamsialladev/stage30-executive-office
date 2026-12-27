from __future__ import annotations

import shutil
import threading
from contextlib import contextmanager

from meridian import paths


def copy_db(source, target):
    """The database and the simulated provider's own file, which belong together."""
    shutil.copy(source, target)
    if paths.provider_path(source).exists():
        shutil.copy(paths.provider_path(source), paths.provider_path(target))
    return target


@contextmanager
def running(db):
    """The real server on a free port. Everything it opened is closed at the end."""
    from meridian.web import server
    s = server.make_server(db)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        yield s
    finally:
        s.shutdown()
        s.server_close()
        s.RequestHandlerClass.app.desk.provider.close()
        s.RequestHandlerClass.app.db.close()
