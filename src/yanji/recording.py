"""Optional observation boundary. Business validation stays with its owner.

Only calls whose results cannot authorize or qualify an action belong here.
Failures remain visible in the caller's result; missing originals are never
replaced with invented records. Interrupts and process termination still escape.
"""
from importlib import import_module
from pathlib import Path

from .json_values import sha256_json


def attempt(missing, label, operation):
    try:
        return operation()
    except Exception as exc:
        missing.append(f"{label}: {type(exc).__name__}: {exc}")
        return None


def scope(task_id, contract, run_id, version=None):
    return dict(task_id=task_id, object_id=contract['id'], version=version,
                contract_sha256=sha256_json(contract), run_id=run_id)


def optional_reference(path):
    missing = []
    value = attempt(missing, 'reference', lambda: import_module('yanji.handoffs').reference(path))
    return value if value is not None else dict(path=str(path), sha256=None,
        reference_status='UNAVAILABLE', error='; '.join(missing))


reference = optional_reference


class Recorder:
    def __init__(self, create, expected=None):
        self.missing = []
        self.expected = Path(expected) if expected is not None else None
        self.delegate = attempt(self.missing, 'journal initialization', create)
        if self.delegate is not None:
            self.expected = getattr(self.delegate, 'expected', self.expected)
            self.missing.extend(getattr(self.delegate, 'missing', []))
            self.delegate.missing = self.missing
        elif not self.missing:
            self.missing.append('journal unavailable')

    def _call(self, name, *args, **kwargs):
        if self.delegate is None:
            return None
        return attempt(self.missing, name, lambda: getattr(self.delegate, name)(*args, **kwargs))

    def emit(self, *args, **kwargs):
        return self._call('emit', *args, **kwargs)

    def available(self, *args, **kwargs):
        return self._call('available', *args, **kwargs)

    def capture(self, *args, **kwargs):
        return self._call('capture', *args, **kwargs)

    def receive_grant(self, *args, **kwargs):
        return self._call('receive_grant', *args, **kwargs)

    def descriptor(self):
        return self._call('descriptor') or dict(expected=str(self.expected), plan_sha256=None)

    @property
    def slots(self):
        return getattr(self.delegate, 'slots', {})

    def summary(self):
        value = self._call('summary') or dict(plan_sha256=None, scope='UNAVAILABLE', checks=[])
        value['missing'] = list(dict.fromkeys([*value.get('missing', []), *self.missing]))
        return value


class Journal:
    @staticmethod
    def begin(root, expected, *args, **kwargs):
        return Recorder(lambda: import_module('yanji.handoffs').Journal.begin(root, expected, *args, **kwargs), expected)


def agent_basis(order, spec):
    """Capture launch resolution now. Later review must not consult this host's PATH."""
    def runtime():
        from . import processes
        python = processes.base_python()
        argv = processes.expand_argv(spec["argv"], {"python": python})
        return {"python": python, "requested": argv[0], "executable": processes.resolve_executable(argv[0])}
    missing = []
    resolved = attempt(missing, "agent command", runtime)
    return {"order": order, "agent_configuration": spec, "runtime": resolved, "missing": missing}


def check_journal(root, contract, store, workspace):
    """Validate a requested output directory before any command can run."""
    from .artifacts import checked_path, paths_overlap
    from .exchange import PROTOCOL
    # Caller configuration must never direct optional writes into business input.
    # These checks precede the optional module and its writer initialization.
    selected = [c['adapter'] for c in contract['checks'] if c['adapter']['kind']=='command']
    target = checked_path(Path(root), exists=False)
    if not any(c.get('protocol')==PROTOCOL for c in selected):
        raise ValueError('Select a public-message command checker to record handoffs')
    if any(paths_overlap(target, p) for p in [store, workspace, *(Path(c['pack']) for c in selected)]):
        raise ValueError('Keep the handoff folder separate from the workspace, store and checker')
    return target


def uses_current_channels(state, contract):
    """Keep the unconfirmed, built-in demonstration on its original path."""
    return bool(state.get("control_authority") or any(
        c["adapter"]["kind"] == "command" or c.get("review") for c in contract["checks"]))


def verification(store, task_id, attempt, request, contract, selected=None, *, state=None):
    task = store.task_dir(task_id)
    if state is None:
        state = {"control_authority": (task / "control").exists()}
    if not uses_current_channels(state, contract):
        return None
    expected = task / "expected" / (attempt.name + ".json")
    journal = Recorder(lambda: import_module("yanji.handoffs").verification(
        task, expected, attempt, request, contract, selected, bool(state.get("control_authority"))), expected)
    if journal.delegate is not None and journal.delegate.expected is not None:
        note(store, task_id, journal)
    return journal


def checker_record(root, request, *, reply=None):
    # Protocol validation is necessary input validation, outside the observer.
    from . import exchange
    exchange.validate(request, event='check_request')
    if reply is not None:
        exchange.validate(reply, event='observation', parent=request)
    missing = []
    return attempt(missing, 'checker journal', lambda: import_module(
        'yanji.check_channels')._checker_record(root, request, reply=reply))


def operator_journal(path, *args, **kwargs):
    expected = Path(path).with_name(Path(path).name + '.expected.json')
    return Recorder(lambda: import_module('yanji.handoffs').operator_journal(path, *args, **kwargs), expected)


def optional_open(expected):
    return Recorder(lambda: import_module('yanji.handoffs').Journal.open(expected), expected)


def operator_receiver(path):
    return Recorder(lambda: import_module('yanji.handoffs').operator_receiver(path))


def note(store, task_id, journal):
    if journal.delegate is not None:
        attempt(journal.missing, 'plan history', lambda: import_module('yanji.handoffs').note(store, task_id, journal.delegate))


def archive_operator(journal, task):
    if journal.delegate is not None:
        attempt(journal.missing, 'operator archive', lambda: import_module('yanji.handoffs').archive_operator(journal.delegate, task))


def plan_readbacks(*args, missing=None):
    missing = [] if missing is None else missing
    plans = attempt(missing, 'readback plans',
                    lambda: import_module('yanji.handoffs').plan_readbacks(*args, missing=missing)) or {}
    return {key: Recorder(lambda: value) for key, value in plans.items()}


class DeliveryObservation:
    """The exporter supplies a checked ID. No recorder can approve a version."""
    def __init__(self, store, state, destination, delivery_id, missing):
        self.delivery_id = delivery_id
        self.directory = store.task_dir(state['id']) / 'deliveries' / self.delivery_id
        self.missing = missing
        self.published = False
        self.verification_requested = False
        self.observer = attempt(self.missing, 'delivery recorder initialization', lambda:
            import_module('yanji.trace').DeliveryTrace(store, state, destination, delivery_id=self.delivery_id))
        self.journal = getattr(self.observer, 'journal', None)
        if self.observer is not None:
            self.missing.extend(self.observer.missing)
            self.observer.missing = self.missing

    def received(self, verified):
        if self.observer is not None:
            attempt(self.missing, 'delivery received record', lambda: self.observer.received(verified))

    def staged(self, receipt, digest):
        if self.observer is not None:
            attempt(self.missing, 'delivery receipt record', lambda: self.observer.staged(receipt, digest))

    def capture_source(self):
        from .proof import ReportTarget
        if self.observer is None:
            return None
        self.observer.verification_started = True
        return ReportTarget(self.directory / 'source', self.delivery_id, self.journal, self.missing)

    def finish(self, status, error=None):
        if self.observer is not None:
            self.observer.published = self.published
            self.observer.staging = getattr(self, 'staging', None)
            attempt(self.missing, 'delivery outcome record', lambda: self.observer.finish(status, error))
