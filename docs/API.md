# Local API and file watcher

Start the Python server first. All endpoints bind to 127.0.0.1 only.

- `GET /api/apps`: List slugs, descriptions, source links, and input instructions.
- `POST /api/run/<slug>`: Analyze input. Send `Content-Type: application/json` and `X-Workbench: local`. The body accepts a text string, an array of file objects (name and Base64 content), an options dictionary, and the optional boolean `save`.
- `GET /api/history`: Recent run metadata. The request input is never stored.
- `GET /api/history/<id>`: Retrieve an output only if it was saved and is still in retention.
- `GET /api/events?after=<id>`: Long-poll for new completed run metadata.
- `DELETE /api/history/<id>`: Remove one stored run and its report; requires `X-Workbench: local`.

From a terminal you can use Python without writing HTTP requests by hand:

```sh
python input_watch.py s3-event-reconciler path/to/supported-export --once
```

Without `--once`, the watcher processes subsequent stable file changes. It skips unchanged files and retries a temporarily unavailable server. Add `--options` with a JSON object for project-specific controls. Running a CI or webhook consumer on another device is not supported; never expose this local port to the internet.
