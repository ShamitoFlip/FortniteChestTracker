"""Registro editable de partidas Excel, con revisiones, respaldos y exportación."""
from bisect import bisect_left
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time
import hashlib
import io
import math
import os
from pathlib import Path
import re
import tempfile
import unicodedata
from uuid import uuid4
from zipfile import BadZipFile
from xml.etree.ElementTree import ParseError

from app_paths import user_data_root

DEFAULT_EXCEL_PATH = user_data_root() / 'reportes' / 'cofres_por_partida.xlsx'
HEADERS = ('Partida', 'Cofres', 'Fecha', 'Hora')
PERIOD_HEADER = 'Período'
DURATION_HEADER = 'Duración (s)'
_TRACKER_MAGIC = 'FortniteChestTracker:registro:1'


@dataclass(frozen=True)
class SavedMatch:
    match_number: int
    count: int
    path: Path
    match_count: int | None = None
    group: str = ''
    elapsed_seconds: float | None = None


@dataclass(frozen=True)
class MatchEntry:
    number: int
    count: int
    day: object
    clock: object
    group: str
    elapsed_seconds: float | None = None


@dataclass(frozen=True)
class RegisterSnapshot:
    matches: tuple
    groups: tuple
    active_group: str
    last_match_number: int
    revision: str


@dataclass
class _RegisterState:
    sheet: object
    matches: list = field(default_factory=list)
    rows: dict = field(default_factory=dict)
    groups: list = field(default_factory=list)
    highwater: int = 0
    active: object = None
    has_period: bool = False
    has_duration: bool = False
    duration_migrated: bool = False


@contextmanager
def _exclusive_book_lock(path):
    """Bloqueo del SO; el marcador no equivale a un bloqueo persistente."""
    marker = path.with_name('.' + path.name + '.lock')
    with marker.open('a+b') as stream:
        if stream.tell() == 0:
            stream.write(b'0')
            stream.flush()
        stream.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise PermissionError('Otro contador está guardando este libro; vuelve a intentarlo.') from exc
        try:
            yield
        finally:
            try:
                stream.seek(0)
                if os.name == 'nt':
                    msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass


def _excel():
    try:
        import openpyxl
        return openpyxl
    except ImportError as exc:
        raise RuntimeError('Falta openpyxl para consultar o guardar partidas en Excel.') from exc


def _valid_count(count):
    return isinstance(count, int) and not isinstance(count, bool) and count >= 0


def _valid_elapsed_seconds(value):
    if value is None:
        return True
    try:
        return (isinstance(value, (int, float)) and not isinstance(value, bool)
                and value >= 0 and math.isfinite(value))
    except OverflowError:
        return False


def _valid_temporal(value, kind):
    if isinstance(value, str):
        return bool(value.strip()) and not value.startswith('=')
    return isinstance(value, (kind, datetime))


def _name(value):
    if not isinstance(value, str):
        raise ValueError('El nombre del período debe ser texto.')
    value = unicodedata.normalize('NFC', value.strip())
    if not value or len(value) > 80 or value[0] in '=+-@' or re.search(r'[\x00-\x1f]', value):
        raise ValueError('Usa un nombre de período de 1 a 80 caracteres, sin fórmulas ni controles.')
    return value


def _as_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        for pattern in ('%d/%m/%Y', '%Y-%m-%d', '%d-%m-%Y', '%d/%m/%Y %H:%M:%S', '%Y-%m-%d %H:%M:%S'):
            try:
                return datetime.strptime(value.strip(), pattern).date()
            except ValueError:
                pass
    raise ValueError('Hay una fecha que no se puede interpretar para exportar.')


def _as_time(value):
    if isinstance(value, datetime):
        value = value.time()
    if isinstance(value, time):
        return value.replace(tzinfo=None, microsecond=0)
    if isinstance(value, str):
        try:
            return time.fromisoformat(value.strip()).replace(tzinfo=None, microsecond=0)
        except ValueError:
            pass
    raise ValueError('Hay una hora que no se puede interpretar para exportar.')


def _day_group(value):
    try:
        return 'Día ' + _as_date(value).strftime('%d/%m/%Y')
    except ValueError:
        return 'Sin fecha reconocible'


def _today_group():
    return _day_group(datetime.now().astimezone().date())


def _remember(state, name):
    name = _name(name)
    for current in state.groups:
        if current.casefold() == name.casefold():
            return current
    state.groups.append(name)
    return name


def _active_group(state):
    active = state.active if state.active is not None else _today_group()
    return next((name for name in state.groups if name.casefold() == active.casefold()), active)


def _groups(state):
    result = list(state.groups)
    active = _active_group(state)
    if active not in result:
        result.append(active)
    return tuple(result)


def _find_group(state, name):
    wanted = _name(name).casefold()
    for current in _groups(state):
        if current.casefold() == wanted:
            return current
    raise ValueError('Ese período ya no existe. Actualiza el registro.')


def _snapshot(state, revision):
    return RegisterSnapshot(tuple(state.matches), _groups(state),
                            _active_group(state),
                            state.highwater, revision)


def _read_state(workbook):
    if 'Partidas' not in workbook.sheetnames:
        raise ValueError('El libro no contiene la hoja Partidas esperada; se conserva sin cambios.')
    sheet = workbook['Partidas']
    if tuple(sheet.cell(1, column).value for column in range(1, 5)) != HEADERS:
        raise ValueError('Las columnas del libro deben ser Partida, Cofres, Fecha y Hora.')
    fifth = sheet.cell(1, 5).value if sheet.max_column >= 5 else None
    sixth = sheet.cell(1, 6).value if sheet.max_column >= 6 else None
    if fifth not in (None, PERIOD_HEADER):
        raise ValueError('La hoja Partidas contiene columnas ajenas al registro esperado.')
    if sixth not in (None, DURATION_HEADER) or sixth == DURATION_HEADER and fifth != PERIOD_HEADER:
        raise ValueError('La hoja Partidas contiene columnas ajenas al registro esperado.')
    if any(sheet.cell(1, column).value is not None for column in range(7, sheet.max_column + 1)):
        raise ValueError('La hoja Partidas contiene columnas ajenas al registro esperado.')
    state = _RegisterState(sheet, has_period=fifth == PERIOD_HEADER,
                           has_duration=sixth == DURATION_HEADER)
    if '_Tracker' in workbook.sheetnames:
        metadata = workbook['_Tracker']
        if metadata['A1'].value != _TRACKER_MAGIC or metadata['A2'].value != 'HighWater' or metadata['A3'].value != 'ActiveGroup':
            raise ValueError('La hoja _Tracker no pertenece a este registro; no se sobrescribe.')
        highwater = metadata['B2'].value
        if not _valid_count(highwater):
            raise ValueError('El identificador histórico del registro no es válido.')
        state.highwater = highwater
        names = [row[0] for row in metadata.iter_rows(min_row=5, max_col=1, values_only=True) if row[0] is not None]
        for name in names:
            clean = _name(name)
            if any(g.casefold() == clean.casefold() for g in state.groups):
                raise ValueError('Hay nombres de período duplicados en el registro.')
            state.groups.append(clean)
        active = metadata['B3'].value
        if active is not None:
            state.active = _remember(state, active)
    for row_number, row in enumerate(sheet.iter_rows(min_row=2, values_only=True), 2):
        if all(value is None for value in row):
            continue
        values = list(row) + [None] * max(0, 6 - len(row))
        label, count, day, clock, group, elapsed = values[:6]
        match = re.fullmatch(r'Partida ([1-9][0-9]*)', label) if isinstance(label, str) else None
        if (match is None or not _valid_count(count) or not _valid_temporal(day, date)
                or not _valid_temporal(clock, time) or any(v is not None for v in values[6:])
                or not state.has_period and group is not None
                or not _valid_elapsed_seconds(elapsed)
                or not state.has_duration and elapsed is not None):
            raise ValueError('La hoja Partidas contiene una fila incompleta o incompatible; no se modifica.')
        number = int(match.group(1))
        if number in state.rows:
            raise ValueError('Hay partidas duplicadas en el libro; no se modifica.')
        group = _remember(state, _day_group(day) if group is None or group == '' else group)
        state.matches.append(MatchEntry(number, count, day, clock, group, elapsed))
        state.rows[number] = row_number
        state.highwater = max(state.highwater, number)
    return state


def _open_book(original, read_only=False):
    openpyxl = _excel()
    if original is None:
        workbook = openpyxl.Workbook()
        workbook.active.title = 'Partidas'
        workbook.active.append(HEADERS)
        _style_sheet(workbook.active)
        return workbook
    try:
        return openpyxl.load_workbook(io.BytesIO(original), read_only=read_only, data_only=False)
    except (BadZipFile, openpyxl.utils.exceptions.InvalidFileException,
            ValueError, KeyError, TypeError, ParseError, SyntaxError) as exc:
        raise ValueError('El libro de partidas está dañado o no es válido; no se modifica.') from exc


def _style_sheet(sheet):
    openpyxl = _excel()
    for column, width in (('A', 20), ('B', 14), ('C', 18), ('D', 16), ('E', 28), ('F', 18)):
        sheet.column_dimensions[column].width = width
    for cell in sheet[1]:
        cell.font = openpyxl.styles.Font(bold=True)
    sheet.freeze_panes = 'A2'


def _period_column(state):
    if not state.has_period:
        state.sheet.cell(1, 5, PERIOD_HEADER)
        for entry in state.matches:
            state.sheet.cell(state.rows[entry.number], 5, entry.group)
        state.has_period = True


def _duration_column(state):
    if not state.has_duration:
        _period_column(state)
        header = state.sheet.cell(1, 6, DURATION_HEADER)
        header.font = _excel().styles.Font(bold=True)
        state.sheet.column_dimensions['F'].width = 18
        state.has_duration = True
        state.duration_migrated = True


def _write_metadata(workbook, state):
    metadata = workbook['_Tracker'] if '_Tracker' in workbook.sheetnames else workbook.create_sheet('_Tracker')
    if metadata.max_row:
        metadata.delete_rows(1, metadata.max_row)
    metadata.append((_TRACKER_MAGIC,))
    metadata.append(('HighWater', state.highwater))
    metadata.append(('ActiveGroup', state.active))
    metadata.append(('Groups',))
    for group in state.groups:
        metadata.append((group,))
    metadata.sheet_state = 'hidden'


def _revision(content):
    return hashlib.sha256(content).hexdigest() if content is not None else ''


def _validate_number(number):
    if not isinstance(number, int) or isinstance(number, bool) or number <= 0:
        raise ValueError('El número de partida debe ser un entero positivo.')


def _sheet_name(name, used):
    title = re.sub(r'[\[\]:*?/\\]', ' ', name)
    title = ' '.join(title.split()).strip("' ") or 'Período'
    base = title[:31].rstrip("' ") or 'Período'
    title = base
    index = 2
    while title.casefold() in used:
        suffix = f' ({index})'
        title = base[:31 - len(suffix)].rstrip("' ") + suffix
        index += 1
    used.add(title.casefold())
    return title


def _write_entries(sheet, entries):
    sheet.append(HEADERS + (PERIOD_HEADER, DURATION_HEADER))
    _style_sheet(sheet)
    for entry in entries:
        sheet.append((f'Partida {entry.number}', entry.count, _as_date(entry.day), _as_time(entry.clock),
                      entry.group, entry.elapsed_seconds))
        sheet.cell(sheet.max_row, 3).number_format = 'dd/mm/yyyy'
        sheet.cell(sheet.max_row, 4).number_format = 'hh:mm:ss'
        sheet.cell(sheet.max_row, 6).number_format = '0.000'
    sheet.auto_filter.ref = f'A1:F{sheet.max_row}'


class ExcelMatchLog:
    """Registro sin base de datos: cada operación relee y valida el libro vigente."""
    def __init__(self, path=DEFAULT_EXCEL_PATH):
        self.path = Path(path).expanduser().resolve()
        if self.path.suffix.lower() != '.xlsx':
            raise ValueError('El registro de partidas requiere un archivo .xlsx.')
        self._snapshot_cache = None

    def snapshot(self):
        if not self.path.exists():
            self._snapshot_cache = None
            today = _today_group()
            return RegisterSnapshot((), (today,), today, 0, '')
        original = self.path.read_bytes()
        revision = _revision(original)
        today = _today_group()
        cached = self._snapshot_cache
        # Leer y verificar el contenido incluso si tamaño y fecha no cambiaron.
        if cached is not None and cached[:2] == (revision, today):
            return cached[2]
        self._snapshot_cache = None
        workbook = _open_book(original, read_only=True)
        try:
            snapshot = _snapshot(_read_state(workbook), revision)
            self._snapshot_cache = (revision, today, snapshot)
            return snapshot
        finally:
            workbook.close()

    def last_match_number(self):
        """Último ID emitido, distinto del número actual de filas tras eliminar partidas."""
        return self.snapshot().last_match_number

    def _backup(self, original):
        folder = self.path.parent / 'respaldo'
        folder.mkdir(parents=True, exist_ok=True)
        filename = self.path.stem + '_' + datetime.now().strftime('%Y%m%d_%H%M%S_%f') + '_' + uuid4().hex[:8] + '.xlsx'
        with (folder / filename).open('xb') as stream:
            stream.write(original)

    def _mutate(self, operation, expected_revision=None, backup=False):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        workbook = None
        with _exclusive_book_lock(self.path):
            try:
                original = self.path.read_bytes() if self.path.exists() else None
                revision = _revision(original)
                if expected_revision is not None and expected_revision != revision:
                    raise RuntimeError('El registro cambió desde que lo abriste. Actualiza antes de editar.')
                workbook = _open_book(original)
                state = _read_state(workbook)
                changed, payload = operation(state)
                if not changed:
                    return _snapshot(state, revision), payload
                _write_metadata(workbook, state)
                last_row = max(state.rows.values(), default=1)
                last_column = 'F' if state.has_duration else 'E' if state.has_period else 'D'
                state.sheet.auto_filter.ref = f'A1:{last_column}{last_row}'
                if (backup or state.duration_migrated) and original is not None:
                    self._backup(original)
                descriptor, name = tempfile.mkstemp(prefix='.' + self.path.stem + '.', suffix='.tmp.xlsx', dir=self.path.parent)
                os.close(descriptor)
                temporary = Path(name)
                workbook.save(temporary)
                current = self.path.read_bytes() if self.path.exists() else None
                if current != original:
                    raise RuntimeError('El libro cambió durante el guardado; se conserva la versión actual.')
                completed = _snapshot(state, _revision(temporary.read_bytes()))
                os.replace(temporary, self.path)
                temporary = None
                return completed, payload
            finally:
                if workbook is not None:
                    try:
                        workbook.close()
                    except OSError:
                        pass
                if temporary is not None:
                    try:
                        temporary.unlink(missing_ok=True)
                    except OSError:
                        pass

    def save(self, count, *, elapsed_seconds=None):
        if not _valid_count(count):
            raise ValueError('El total de cofres debe ser un entero mayor o igual que cero.')
        if not _valid_elapsed_seconds(elapsed_seconds):
            raise ValueError('La duración debe ser un número finito mayor o igual que cero, o None.')
        elapsed_seconds = None if elapsed_seconds is None else round(float(elapsed_seconds), 3)

        def append(state):
            if elapsed_seconds is not None:
                _duration_column(state)
            now = datetime.now().astimezone()
            group = _remember(state, state.active if state.active is not None else _day_group(now))
            if state.active is not None:
                _period_column(state)
            number = state.highwater + 1
            row = max(state.rows.values(), default=1) + 1
            values = (f'Partida {number}', count, now.date(), now.replace(tzinfo=None, microsecond=0).time())
            for column, value in enumerate(values, 1):
                state.sheet.cell(row, column, value)
            state.sheet.cell(row, 3).number_format = 'dd/mm/yyyy'
            state.sheet.cell(row, 4).number_format = 'hh:mm:ss'
            if state.has_period:
                state.sheet.cell(row, 5, group)
            if state.has_duration:
                state.sheet.cell(row, 6, elapsed_seconds)
                state.sheet.cell(row, 6).number_format = '0.000'
            state.highwater = number
            state.rows[number] = row
            state.matches.append(MatchEntry(number, count, values[2], values[3], group, elapsed_seconds))
            result = SavedMatch(number, count, self.path, len(state.matches), group, elapsed_seconds)
            return True, result

        _, result = self._mutate(append)
        return result

    def update_match(self, number, count, group=None, expected_revision=None):
        _validate_number(number)
        if not _valid_count(count):
            raise ValueError('El total de cofres debe ser un entero mayor o igual que cero.')
        if group is not None:
            group = _name(group)

        def update(state):
            entry = next((m for m in state.matches if m.number == number), None)
            if entry is None:
                raise ValueError('La partida ya no existe. Actualiza el registro.')
            selected = entry.group if group is None else _find_group(state, group)
            if entry.count == count and entry.group == selected:
                return False, None
            _period_column(state)
            state.sheet.cell(state.rows[number], 2, count)
            state.sheet.cell(state.rows[number], 5, selected)
            state.matches = [replace(m, count=count, group=selected) if m.number == number else m for m in state.matches]
            return True, None

        return self._mutate(update, expected_revision, backup=True)[0]

    def delete_match(self, number, expected_revision=None):
        _validate_number(number)

        def delete(state):
            row = state.rows.get(number)
            if row is None:
                raise ValueError('La partida ya no existe. Actualiza el registro.')
            _period_column(state)
            state.sheet.delete_rows(row, 1)
            state.matches = [m for m in state.matches if m.number != number]
            state.rows = {key: value - (value > row) for key, value in state.rows.items() if key != number}
            return True, None

        return self._mutate(delete, expected_revision, backup=True)[0]

    def create_group(self, name, activate=True, expected_revision=None):
        name = _name(name)
        if not isinstance(activate, bool):
            raise ValueError('activate debe ser verdadero o falso.')

        def create(state):
            if any(group.casefold() == name.casefold() for group in _groups(state)):
                raise ValueError('Ya existe un período con ese nombre.')
            _remember(state, name)
            if activate:
                state.active = name
            _period_column(state)
            return True, None

        return self._mutate(create, expected_revision)[0]

    def rename_group(self, old, new, expected_revision=None):
        new = _name(new)

        def rename(state):
            previous = _find_group(state, old)
            if previous == new:
                return False, None
            if any(g.casefold() == new.casefold() and g.casefold() != previous.casefold() for g in _groups(state)):
                raise ValueError('Ya existe un período con ese nombre.')
            active_before = _active_group(state)
            _period_column(state)
            for entry in state.matches:
                if entry.group == previous:
                    state.sheet.cell(state.rows[entry.number], 5, new)
            state.matches = [replace(m, group=new) if m.group == previous else m for m in state.matches]
            state.groups = [new if g == previous else g for g in state.groups]
            if new not in state.groups:
                state.groups.append(new)
            if active_before == previous:
                state.active = new
            return True, None

        return self._mutate(rename, expected_revision, backup=True)[0]

    def delete_group(self, name, expected_revision=None):
        """Eliminar un período y sus partidas; conserva los identificadores emitidos."""
        name = _name(name)

        def delete(state):
            selected = _find_group(state, name)
            active_before = _active_group(state)
            _period_column(state)
            numbers = {entry.number for entry in state.matches if entry.group == selected}
            deleted_rows = sorted(state.rows[number] for number in numbers)
            # Borrar desde abajo evita desplazar las filas que todavía se van a quitar.
            for row in reversed(deleted_rows):
                state.sheet.delete_rows(row, 1)
            state.matches = [entry for entry in state.matches if entry.number not in numbers]
            state.rows = {number: row - bisect_left(deleted_rows, row)
                          for number, row in state.rows.items() if number not in numbers}
            state.groups = [group for group in state.groups if group != selected]
            if active_before == selected:
                state.active = None
            return True, None

        return self._mutate(delete, expected_revision, backup=True)[0]

    def set_active_group(self, name_or_None, expected_revision=None):
        if name_or_None is not None:
            name_or_None = _name(name_or_None)

        def select(state):
            selected = None if name_or_None is None else _find_group(state, name_or_None)
            if state.active == selected:
                return False, None
            state.active = selected
            if selected is not None:
                _remember(state, selected)
                _period_column(state)
            return True, None

        return self._mutate(select, expected_revision)[0]

    def export(self, destination, group=None, overwrite=False):
        destination = Path(destination).expanduser().resolve()
        if destination.suffix.lower() != '.xlsx':
            raise ValueError('La exportación requiere un archivo .xlsx.')
        if not isinstance(overwrite, bool):
            raise ValueError('overwrite debe ser verdadero o falso.')
        if destination == self.path or (destination.exists() and self.path.exists() and os.path.samefile(destination, self.path)):
            raise ValueError('Elige otro archivo; exportar no puede reemplazar el registro original.')
        snapshot = self.snapshot()
        groups = snapshot.groups
        if group is not None:
            wanted = _name(group).casefold()
            selected = next((g for g in groups if g.casefold() == wanted), None)
            if selected is None:
                raise ValueError('Ese período ya no existe. Actualiza el registro.')
            groups = (selected,)
        if destination.exists() and not overwrite:
            raise FileExistsError('El archivo de exportación ya existe; elige otro nombre o confirma reemplazarlo.')
        workbook = _excel().Workbook()
        summary = workbook.active
        summary.title = 'Resumen'
        summary.append(('Período', 'Partidas', 'Cofres'))
        used = {'resumen', 'history'}
        total_matches = total_chests = 0
        temporary = None
        try:
            for name in groups:
                entries = tuple(m for m in snapshot.matches if m.group == name)
                chests = sum(m.count for m in entries)
                summary.append((name, len(entries), chests))
                total_matches += len(entries)
                total_chests += chests
                sheet = workbook.create_sheet(_sheet_name(name, used))
                _write_entries(sheet, entries)
            summary.append(('TOTAL', total_matches, total_chests))
            _style_sheet(summary)
            summary.column_dimensions['A'].width = 42
            summary.auto_filter.ref = f'A1:C{summary.max_row}'
            destination.parent.mkdir(parents=True, exist_ok=True)
            with _exclusive_book_lock(destination):
                original = destination.read_bytes() if destination.exists() else None
                if original is not None and not overwrite:
                    raise FileExistsError('El archivo de exportación ya existe; no se reemplaza.')
                descriptor, name = tempfile.mkstemp(prefix='.' + destination.stem + '.', suffix='.tmp.xlsx', dir=destination.parent)
                os.close(descriptor)
                temporary = Path(name)
                workbook.save(temporary)
                current = destination.read_bytes() if destination.exists() else None
                if current != original:
                    raise RuntimeError('La exportación de destino cambió; no se reemplaza.')
                if overwrite:
                    os.replace(temporary, destination)
                elif os.name == 'nt':
                    os.rename(temporary, destination)
                else:
                    os.link(temporary, destination)
                    temporary.unlink()
                temporary = None
            return destination
        finally:
            workbook.close()
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass
