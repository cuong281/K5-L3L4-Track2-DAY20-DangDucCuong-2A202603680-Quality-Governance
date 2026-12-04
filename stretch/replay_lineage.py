import argparse
import os
import sys
from pathlib import Path
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen
import json

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.io import canonical, read_jsonl, write_json
from lib.paths import RESULTS
from lib.runevent import NAMESPACE, validate
from urllib.error import HTTPError

LOOPBACK = {"127.0.0.1", "localhost", "::1", "api"}


def replay(events, url, out):
    """Nhận đường dẫn JSONL, địa chỉ API và tệp JSON kết quả.
    Trả danh sách mã HTTP đã nhận (theo thứ tự event) và ghi kèm danh sách job vào tệp out.
    Xác thực schema mỗi event trước khi gửi. Phân biệt lỗi HTTP với mã 200 hoặc 201.
    Ca full gửi 8 event. Run A nhận 8 mã HTTP 201.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch7 s75–s82.
    """
    parts = urlsplit(url)
    if parts.scheme != "http" or parts.hostname not in LOOPBACK:
        raise ValueError("Chỉ phát lại tới Marquez cục bộ (127.0.0.1 hoặc service api của compose)")
    events = list(read_jsonl(events))
    for event in events:
        validate(event)  # xác thực hết trước khi gửi để không đẩy nửa lô

    codes = []
    for event in events:
        request = Request(url, data=canonical(event).encode("utf-8"), method="POST",
                          headers={"Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=30) as response:
                code = response.status
        except HTTPError as error:
            raise RuntimeError(f"Marquez trả HTTP {error.code} cho run {event['run']['runId']}") from error
        if code not in (200, 201):
            raise RuntimeError(f"Marquez trả mã {code} không mong đợi")
        codes.append(code)

    # Đọc lại job từ API để so runId với events.jsonl.
    api = f"{parts.scheme}://{parts.netloc}/api/v1"
    with urlopen(f"{api}/namespaces/{quote(NAMESPACE, safe='')}/jobs?limit=100", timeout=30) as response:
        jobs = json.loads(response.read().decode("utf-8")).get("jobs", [])
    sent = {}
    for event in events:
        sent.setdefault(event["job"]["name"], set()).add(event["run"]["runId"])
    summary = []
    for job in sorted(jobs, key=lambda j: j.get("name", "")):
        latest = (job.get("latestRun") or {}).get("id")
        summary.append({
            "name": job.get("name"),
            "latest_run_id": latest,
            "latest_run_state": (job.get("latestRun") or {}).get("state"),
            "run_id_matches_events": latest in sent.get(job.get("name"), set()),
            "inputs": sorted(d.get("name") for d in job.get("inputs") or []),
            "outputs": sorted(d.get("name") for d in job.get("outputs") or []),
        })
    write_json(out, {"url": url, "events": len(events), "http_codes": codes, "jobs": summary})
    return codes


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Phát lại RunEvent vào Marquez")
    parser.add_argument("--events", type=Path, default=RESULTS / "lineage/full/events.jsonl")
    port = int(os.environ.get("LAB_PORT_BASE", 29200)) + 1
    parser.add_argument("--url", default=f"http://127.0.0.1:{port}/api/v1/lineage")
    parser.add_argument("--out", type=Path, default=RESULTS / "stretch/marquez_jobs.json")
    args = parser.parse_args()
    replay(args.events, args.url, args.out)
