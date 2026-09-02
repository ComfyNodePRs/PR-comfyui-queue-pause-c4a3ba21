"""Queue Pause for ComfyUI.

Adds a Pause / Resume toggle for the prompt queue. While paused the worker
thread does not pull the next job; whatever is generating right now finishes
untouched, and queued jobs simply wait. Nothing is removed, reordered, or
persisted. No node types, no database, no changes to the queue itself.

HTTP:
  POST /queue_pause/pause[?unload=1]  -> {"paused": true,  ...}   (unload=1: free VRAM once the
                                                                  running job has finished)
  POST /queue_pause/resume            -> {"paused": false, ...}
  GET  /queue_pause/status            -> {"paused": bool, "since": float|null, "unload": bool}

Websocket event "queue_pause" carries the same payload on every change.

Implementation note: this wraps execution.PromptQueue.get, the call the
worker makes to take the next job. That is not a public API; if a ComfyUI
refactor renames it or changes its signature, this extension logs a warning,
leaves the original in place, and does nothing.
"""
import inspect
import logging
import threading
import time

from aiohttp import web

log = logging.getLogger("queue_pause")

# Poll slice while running. A pause request takes effect within this window;
# a job submitted inside it can still start (50 ms, CPU cost is negligible).
_SLICE_SECONDS = 0.05

_RUN = threading.Event()
_RUN.set()  # set = running, clear = paused
_paused_since = None
_unload_requested = False   # free VRAM once the running job has finished
_state_lock = threading.Lock()


def _state():
    return {"paused": not _RUN.is_set(), "since": _paused_since, "unload": _unload_requested}


def _install_patch():
    try:
        import execution
    except Exception as exc:  # pragma: no cover - only on unusual layouts
        log.warning("queue_pause: cannot import execution (%s); pause disabled", exc)
        return False

    queue_cls = getattr(execution, "PromptQueue", None)
    orig_get = getattr(queue_cls, "get", None)
    if queue_cls is None or orig_get is None:
        log.warning("queue_pause: PromptQueue.get not found; pause disabled")
        return False
    # Module reload: always re-wrap the ORIGINAL so the new _RUN event is used.
    orig_get = getattr(orig_get, "_queue_pause_orig", orig_get)
    try:
        params = inspect.signature(orig_get).parameters
    except (TypeError, ValueError):
        params = {}
    if "timeout" not in params:
        log.warning("queue_pause: PromptQueue.get has no 'timeout' parameter; pause disabled")
        return False

    def patched_get(self, timeout=None):
        """Same contract as PromptQueue.get: returns (item, id), or None on timeout."""
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            if not _RUN.is_set():
                _maybe_unload()
                _RUN.wait(_SLICE_SECONDS)
            else:
                try:
                    item = orig_get(self, timeout=_SLICE_SECONDS)
                except TypeError:
                    # Upstream changed the signature under us: step aside for good.
                    log.warning("queue_pause: PromptQueue.get changed; restoring original, pause disabled")
                    queue_cls.get = orig_get
                    return orig_get(self, timeout)
                if item is not None:
                    return item
            if deadline is not None and time.monotonic() >= deadline:
                return None

    patched_get._queue_pause_wrapped = True
    patched_get._queue_pause_orig = orig_get
    queue_cls.get = patched_get
    return True


_ACTIVE = _install_patch()


def _maybe_unload():
    """Runs on the worker thread while paused: free models/VRAM once, if asked."""
    global _unload_requested
    with _state_lock:
        if not _unload_requested:
            return
        _unload_requested = False
    try:
        import comfy.model_management as mm
        mm.unload_all_models()
        mm.soft_empty_cache()
        log.info("queue_pause: models unloaded, VRAM freed while paused")
    except Exception as exc:
        log.warning("queue_pause: unload failed (%s)", exc)
    _broadcast()


def _set_paused(paused: bool, unload: bool = False):
    global _paused_since, _unload_requested
    with _state_lock:
        if paused:
            _unload_requested = bool(unload)
            if _RUN.is_set():
                _RUN.clear()
                _paused_since = time.time()
                log.info("queue_pause: PAUSED - current job finishes, queue holds%s",
                         " (VRAM will be freed)" if unload else "")
        else:
            _unload_requested = False
            if not _RUN.is_set():
                _RUN.set()
                _paused_since = None
                log.info("queue_pause: RESUMED")
    _broadcast()


def _broadcast():
    try:
        from server import PromptServer
        PromptServer.instance.send_sync("queue_pause", _state())
    except Exception as exc:  # no clients yet, or server shutting down
        log.debug("queue_pause: broadcast skipped (%s)", exc)


def _register_routes():
    try:
        from server import PromptServer
        routes = PromptServer.instance.routes
    except Exception as exc:
        log.warning("queue_pause: PromptServer unavailable (%s); routes not registered", exc)
        return

    @routes.post("/queue_pause/pause")
    async def _pause(request):
        if not _ACTIVE:
            return web.json_response({"error": "queue_pause inactive"}, status=503)
        unload = request.query.get("unload", "").lower() in ("1", "true", "yes")
        if not unload and request.can_read_body:
            try:
                body = await request.json()
                unload = bool(body.get("unload", False)) if isinstance(body, dict) else False
            except Exception:
                unload = False
        _set_paused(True, unload=unload)
        return web.json_response(_state())

    @routes.post("/queue_pause/resume")
    async def _resume(request):
        if not _ACTIVE:
            return web.json_response({"error": "queue_pause inactive"}, status=503)
        _set_paused(False)
        return web.json_response(_state())

    @routes.get("/queue_pause/status")
    async def _status(request):
        body = _state()
        body["active"] = _ACTIVE
        return web.json_response(body)


_register_routes()

WEB_DIRECTORY = "./web"
NODE_CLASS_MAPPINGS = {}
NODE_DISPLAY_NAME_MAPPINGS = {}
