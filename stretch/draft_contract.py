import argparse
import re
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.contracts import load_contract
from lib.io import canonical, read_jsonl, write_json, write_text
from lib.llm import draft
from lib.paths import CONTRACTS, DATA, RESULTS
from stretch.draft_review import review

SAMPLE_LIMIT = 50
# Chỉ gửi trường nghiệp vụ không định danh; bỏ customer_id và delivery_note (có thể chứa PII).
SAMPLE_FIELDS = ("order_id", "status", "amount_vnd", "currency", "event_at")
FENCE = re.compile(r"\A\s*```(?:ya?ml)?\s*\n(.*?)\n?```\s*\Z", re.DOTALL | re.IGNORECASE)


def _sample(limit: int = SAMPLE_LIMIT) -> list[dict]:
    rows = []
    for raw in read_jsonl(DATA / "integration/order_events.jsonl"):
        after = raw.get("after") if isinstance(raw, dict) else None
        source = raw.get("source") if isinstance(raw, dict) else None
        if not isinstance(after, dict) or not isinstance(source, dict):
            continue
        row = {key: after.get(key) for key in SAMPLE_FIELDS}
        row["source_seq"] = source.get("source_seq")
        rows.append(row)
        if len(rows) >= limit:
            break
    return rows


def _parse(reply: str):
    """Đọc YAML trả về (bỏ code fence nếu có); trả dict hợp đồng hoặc None nếu sai cấu trúc."""
    text = reply or ""
    fenced = FENCE.match(text)
    if fenced:
        text = fenced.group(1)
    try:
        document = yaml.safe_load(text)
    except yaml.YAMLError:
        return None
    if not isinstance(document, dict):
        return None
    schema = document.get("schema")
    if not isinstance(schema, list) or not schema or not isinstance(schema[0], dict):
        return None
    props = schema[0].get("properties")
    if not isinstance(props, list) or not all(isinstance(p, dict) and isinstance(p.get("name"), str)
                                              for p in props):
        return None
    return document


def run(out):
    """Nhận thư mục results cần ghi bản nháp, đối chiếu và usage.
    Trả danh sách vấn đề từ bản nháp so với hợp đồng chuẩn.
    Xử lý YAML sai hoặc YAML bọc trong code fence. Mặc định mock.
    Mẫu tối đa 50 lần nhận cho bản nháp mock có 4 sai lệch.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và B-M1 s97.
    """
    out = Path(out)
    rows = _sample()
    messages = [
        {"role": "system", "content": (
            "Bạn là kỹ sư dữ liệu. Trả về DUY NHẤT một hợp đồng dữ liệu YAML theo ODCS 3.2.0, không giải thích. "
            "Cấu trúc: apiVersion: v3.2.0, kind: DataContract, id, version, schema: [ {name: orders, "
            "properties: [ {name, logicalType, required, primaryKey, enum: [{value}], classification} ]} ].")},
        {"role": "user", "content": (
            f"Đề xuất hợp đồng cho bảng orders từ {len(rows)} lần nhận mẫu (JSON, đã lọc trường): "
            + canonical(rows))},
    ]
    reply = draft(messages, out)
    stretch = out / "stretch"
    write_text(stretch / "orders_draft.odcs.yaml", reply if reply.endswith("\n") else reply + "\n")
    document = _parse(reply)
    if document is None:
        issues = ["INVALID_DRAFT"]
    else:
        issues = review(document, load_contract(CONTRACTS / "orders.odcs.yaml"),
                        load_contract(CONTRACTS / "customers.odcs.yaml"))
    write_json(stretch / "draft_review.json", {"sample_rows": len(rows), "issues": issues})
    return issues


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="So bản nháp ODCS với hợp đồng chuẩn")
    parser.add_argument("--out", type=Path, default=RESULTS)
    print("\n".join(run(parser.parse_args().out)))
