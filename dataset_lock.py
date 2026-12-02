"""Exclusión breve entre escritores del dataset; sin bloquear captura ni juego."""
from contextlib import contextmanager
from pathlib import Path
import os


class DatasetBusyError(ValueError):
    """Contención de escritura: se puede reintentar sin ignorar integridad."""


@contextmanager
def dataset_lock(root):
    path=Path(root)/'.yolo-write.lock'
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('a+b') as stream:
        if stream.tell()==0:
            stream.write(b'0');stream.flush()
        stream.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as exc:
            raise DatasetBusyError('Otro proceso está guardando el dataset. Reintenta en un momento.') from exc
        try:
            yield
        finally:
            stream.seek(0)
            if os.name=='nt':msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
            else:fcntl.flock(stream.fileno(),fcntl.LOCK_UN)
