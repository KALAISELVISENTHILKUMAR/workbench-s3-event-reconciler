# S3 Event Reconciler

**Standalone Windows, macOS, and Linux setup:** Python 3.11+. The server opens the app in your browser and runs on this computer only. Run `py -3 server.py` on Windows or `python3 server.py` on macOS/Linux. If the browser does not open, visit the localhost URL printed in the terminal. This repo includes the shared local UI, API, and opt-in history, so the combined workbench is not required.

Default address: http://127.0.0.1:8784/. Run `python verify.py` for this app and HTTP tests. This is an AI-assisted portfolio project; the linked Devpost award belongs to the original team. [Maintainer portfolio](https://github.com/KALAISELVISENTHILKUMAR).

Compare exported AWS S3 notifications before replaying them into an object index. Accepts S3 `Records` directly and nested SNS or Lambda SQS delivery envelopes. The order of records and uploads is the observed delivery order. This reports last seen changes, not authoritative current object state: exports can be incomplete, and deleting one version is not the same as deleting the key.

```sh
python lab.py s3-events.json
python -m unittest discover -v
```

It decodes S3 keys, compares hexadecimal sequencers per bucket/key, and reports duplicate deliveries, older arrivals and conflicting operations. Create/remove events only; a documented S3 test event is allowed but produces no changes. Use sanitized dumps. There is no AWS connection, replay write, or persistent reconciliation database.

Inspiration: [ForestShield](https://devpost.com/software/forestshield-aws-deforestation-detection). Format reference: [AWS event message structure](https://docs.aws.amazon.com/AmazonS3/latest/userguide/notification-content-structure.html).
