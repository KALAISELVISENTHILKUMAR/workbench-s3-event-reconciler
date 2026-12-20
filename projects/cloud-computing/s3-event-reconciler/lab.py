import base64
import binascii
import json

MAX_BYTES = 2_000_000
MAX_ROWS = 2500


def inputs(payload):
    if not isinstance(payload, dict):
        raise ValueError("Expected an input object")
    sources = []
    text = payload.get("text", "")
    if not isinstance(text, str) or len(text.encode("utf-8")) > MAX_BYTES:
        raise ValueError("Pasted text must be UTF-8 and no larger than 2 MB")
    if text.strip():
        sources.append(("pasted", text))
    files = payload.get("files", [])
    if not isinstance(files, list) or len(files) > 8:
        raise ValueError("Upload up to 8 files")
    total = len(text.encode("utf-8"))
    for item in files:
        if not isinstance(item, dict):
            raise ValueError("Invalid upload")
        name, data = item.get("name"), item.get("base64")
        if not isinstance(name, str) or len(name) > 255 or not isinstance(data, str) or len(data) > 2_666_668:
            raise ValueError("Invalid or oversized upload (2 MB per file)")
        try:
            raw = base64.b64decode(data, validate=True)
            total += len(raw)
            if len(raw) > MAX_BYTES or total > 4_000_000:
                raise ValueError("Uploads exceed 4 MB total or 2 MB per file")
            sources.append((name, raw.decode("utf-8-sig")))
        except (binascii.Error, UnicodeError) as error:
            raise ValueError("Uploads must be base64-encoded UTF-8 text") from error
    if not sources:
        raise ValueError("Paste input or upload at least one file")
    options = payload.get("options", {})
    if not isinstance(options, dict):
        raise ValueError("Expected an options object")
    return sources, options


def read_document(text):
    try:
        return json.loads(text)
    except (ValueError, RecursionError) as error:
        raise ValueError("Input does not contain valid JSON") from error


def obj(value, label):
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    return value


def rows(value, label):
    if not isinstance(value, list) or len(value) > MAX_ROWS:
        raise ValueError(f"{label} must contain at most {MAX_ROWS} records")
    return value


def string(value, label, maximum=160):
    if not isinstance(value, str) or not value or len(value) > maximum:
        raise ValueError(f"{label} must be a nonempty string up to {maximum} characters")
    return value


def integer(value, label, low, high):
    if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) < 24:
        value = int(value)
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{label} must be an integer from {low} to {high}")
    return value


def cli():
    import argparse
    from pathlib import Path
    parser = argparse.ArgumentParser(description=INFO["description"])
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--options", default="{}", help="JSON options object")
    args = parser.parse_args()
    uploads = []
    for path in args.files:
        with path.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            parser.error("Each input file must be no larger than 2 MB")
        uploads.append({"name": path.name, "base64": base64.b64encode(raw).decode("ascii")})
    try:
        result = run({"files": uploads, "options": read_document(args.options)})
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2, allow_nan=False))

from collections import defaultdict
import re
from urllib.parse import unquote_plus

INFO = {
    "title": "S3 Event Reconciler",
    "description": "Find retries, out-of-order deliveries and conflicting changes in exported S3 notifications.",
    "input_help": "Upload or paste AWS S3 Records JSON, or an SNS/SQS event that contains it. Use sanitized event exports.",
    "source": "https://devpost.com/software/forestshield-aws-deforestation-detection",
    "example": "s3-events.json",
}


def notifications(doc, depth=0):
    if depth >= 4:
        raise ValueError("Too many nested delivery envelopes")
    if isinstance(doc, list):
        for element in rows(doc, "Documents"):
            yield from notifications(element, depth + 1)
        return
    doc = obj(doc, "Notification document")
    if doc.get("Event") == "s3:TestEvent":
        return
    if isinstance(doc.get("Message"), str):
        yield from notifications(read_document(doc["Message"]), depth + 1)
        return
    for record in rows(doc.get("Records"), "Records"):
        record = obj(record, "Notification record")
        if record.get("eventSource") == "aws:sqs":
            yield from notifications(read_document(string(record.get("body"), "SQS body", MAX_BYTES)), depth + 1)
        elif record.get("EventSource") == "aws:sns":
            wrapper = obj(record.get("Sns"), "SNS envelope")
            yield from notifications(read_document(string(wrapper.get("Message"), "SNS Message", MAX_BYTES)), depth + 1)
        else:
            yield record


def run(payload):
    sources, _ = inputs(payload)
    histories = defaultdict(dict)
    last = {}
    duplicate_count = 0
    ignored_count = 0
    event_count = 0
    delayed = []
    for _, raw in sources:
        for record in notifications(read_document(raw)):
            event_count += 1
            if event_count > MAX_ROWS:
                raise ValueError(f"At most {MAX_ROWS} notification records are supported")
            if record.get("eventSource") != "aws:s3":
                raise ValueError("Expected an AWS S3 notification record")
            version = string(record.get("eventVersion"), "Event version", 16)
            if not version.startswith("2."):
                raise ValueError("Expected S3 event schema version 2.x")
            name = string(record.get("eventName"), "Event name")
            if not name.startswith(("ObjectCreated:", "ObjectRemoved:")):
                ignored_count += 1
                continue
            s3 = obj(record.get("s3"), "s3")
            bucket = string(obj(s3.get("bucket"), "s3.bucket").get("name"), "Bucket")
            details = obj(s3.get("object"), "s3.object")
            raw_key = string(details.get("key"), "Encoded object key", 4096)
            if re.search(r"%(?![0-9A-Fa-f]{2})", raw_key):
                raise ValueError("Malformed percent encoding in S3 key")
            try:
                key = unquote_plus(raw_key, errors="strict")
            except UnicodeError as error:
                raise ValueError("Object key is not valid UTF-8") from error
            seq = string(details.get("sequencer"), "Object sequencer", 64)
            if not re.fullmatch(r"[0-9a-fA-F]+", seq):
                raise ValueError("S3 sequencer must be hexadecimal")
            sequence = int(seq, 16)
            object_id = (bucket, key)
            version = details.get("versionId")
            if version is not None:
                version = string(version, "Object version ID", 1024)
            signature = (name, version)
            history = histories[object_id]
            slot = history.setdefault(sequence, set())
            if signature in slot:
                duplicate_count += 1
                continue
            if object_id in last and sequence < last[object_id]:
                delayed.append({"bucket": bucket, "key": key, "sequencer": format(sequence, "X")})
            last[object_id] = max(last.get(object_id, sequence), sequence)
            slot.add(signature)
    objects = []
    for (bucket, key), history in sorted(histories.items()):
        seq = max(history)
        candidates = history[seq]
        events = [{"event": event, "version_id": version} for event, version in
                  sorted(candidates, key=lambda pair: (pair[0], pair[1] is not None, pair[1] or ""))]
        reported_conflicts = [format(i, "X") for i in sorted(history) if len(history[i]) > 1]
        objects.append({"bucket": bucket, "key": key, "last_seen_sequence": format(seq, "X"),
                        "last_seen_changes": events, "conflicting_sequences": reported_conflicts})
    return {"records": event_count, "duplicate_deliveries": duplicate_count, "ignored_events": ignored_count,
            "out_of_order": delayed, "objects": objects}


if __name__ == "__main__":
    cli()
