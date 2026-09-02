# ComfyUI Queue Pause

A **Pause / Resume** button for the ComfyUI queue.

- Click **Pause queue**: whatever is generating right now finishes normally. Nothing else starts.
- Click **Resume queue**: the queue continues exactly where it left off.
- Works for everything in the queue: UI runs, API submissions, batches.

No workflow nodes to add. No queue hijacking. No database. About 60 lines of Python and a
toolbar button.

## Install

Clone into `ComfyUI/custom_nodes/` (or install from ComfyUI-Manager once listed) and restart ComfyUI:

```
cd ComfyUI/custom_nodes
git clone https://github.com/grgisme/comfyui-queue-pause
```

Hard-refresh the browser tab after the restart. The button lives in the top bar.

## API

```
POST /queue_pause/pause
POST /queue_pause/resume
GET  /queue_pause/status      -> {"paused": true|false}
```

State changes are broadcast to connected clients as a `queue_pause` websocket event.

## How it works

The extension wraps `PromptQueue.get`, the call the worker thread makes to pull the next job.
While paused, the wrapper simply does not hand out a job. The running job is never touched, so
pausing is always safe, and there is nothing to clean up on resume.

## Caveat

`PromptQueue.get` is not a public API. A future ComfyUI refactor of the queue could require a
one-line update here. There is an open request for a native pause button in the ComfyUI
frontend (Comfy-Org/ComfyUI_frontend#6439); if core ships one, use that instead.

## License

MIT
