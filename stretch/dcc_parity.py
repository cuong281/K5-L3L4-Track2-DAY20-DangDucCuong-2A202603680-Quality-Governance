import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

import duckdb
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.harness import ci_matrix
from lib.io import read_jsonl, read_yaml, write_json
from lib.paths import CONTRACTS, FIXTURES, RESULTS, ROOT, SCHEMAS

DCC_SPEC = "datacontract-cli[duckdb]==1.2.12"
CASES = (("minor_rename", "minor_rename"), ("major_unapproved", "major"), ("major_approved", "major"))
DUCK_TYPES = {"string": "VARCHAR", "integer": "BIGINT", "number": "DOUBLE", "boolean": "BOOLEAN"}
EXPLANATION = (
    "datacontract-cli chỉ thấy hai tệp hợp đồng và dữ liệu: `breaking` so cấu trúc base với candidate, "
    "`ci` kiểm schema và chất lượng của dữ liệu trên server lab. Trên cả ba ca, `breaking` trả 1 vì "
    "đổi tên status → order_status là mất cột và thêm cột, còn `ci` trả 0 vì orders_v2 khớp schema candidate; "
    "DCC không nói minor 1.5.0 phải là major. Hai ca major_unapproved và "
    "major_approved dùng cùng candidate 2.0.0 nên cho cùng mã thoát DCC. Cổng core còn xét những điều "
    "DCC không biết: phiên bản có tăng đủ mức không, registry phê duyệt ở base có đủ consumer bắt buộc và "
    "khớp SHA-256 của đúng candidate không, migration status → order_status có khớp không. Do đó core cho "
    "BLOCK/MISSING_CONSUMER_APPROVAL ở ca chưa duyệt dù DCC không phân biệt, và DCC không thay được cổng phê duyệt."
)


def _as_json(text):
    """Trả kết quả breaking dạng JSON đầy đủ; nếu CLI in thêm chữ thì giữ 2000 ký tự cuối."""
    try:
        return json.loads(text)
    except ValueError:
        return text[-2000:]


def run(out):
    """Nhận thư mục đích cho JUnit và JSON parity.
    Trả danh sách kết quả DCC và core theo ca, đồng thời ghi out/dcc_parity.json dạng
    {"cases": [{"case", "core", "breaking_exit", "ci_exit", ...}], "explanation": "..."}.
    Báo lỗi rõ nếu thiếu CLI. Ghi kết quả CLI kể cả khi phát hiện breaking.
    Ghi 3 ca đối chiếu cho 1 minor và 2 major.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch4 s38–s44.
    """
    uv = shutil.which("uv")
    if not uv:
        raise RuntimeError("Thiếu uv để chạy datacontract-cli (uv tool run --from " + DCC_SPEC + ")")
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    base = CONTRACTS / "orders.odcs.yaml"
    rows = read_jsonl(FIXTURES / "cp3/orders_v2.jsonl")
    # Bảng rich rộng để đường dẫn không bị cắt bằng "…", nhờ đó thay được trọn vẹn.
    env = os.environ | {"PYTHONUTF8": "1", "NO_COLOR": "1", "COLUMNS": "2000"}

    def dcc(*args):
        cmd = [uv, "tool", "run", "--python", "3.12", "--from", DCC_SPEC, "datacontract", *map(str, args)]
        return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", env=env, cwd=ROOT)

    results = []
    with TemporaryDirectory() as tmp:
        tmp = Path(tmp)

        def scrub(text):
            """Thay đường dẫn tạm và thư mục home trên máy bằng nhãn trung tính."""
            for path, label in ((tmp, "<tmp>"), (ROOT, "."), (Path.home(), "<home>")):
                for form in {str(path), path.as_posix(), str(path.resolve()), path.resolve().as_posix()}:
                    text = text.replace(form, label)
            return text

        def scrub_deep(value):
            """Thay đường dẫn trong từng chuỗi của kết quả JSON đã parse (chuỗi JSON thô escape dấu gạch ngược nên không thay trực tiếp được)."""
            if isinstance(value, str):
                return scrub(value)
            if isinstance(value, list):
                return [scrub_deep(item) for item in value]
            if isinstance(value, dict):
                return {key: scrub_deep(item) for key, item in value.items()}
            return value

        def scrub_file(path):
            """Thay đường dẫn trong JUnit; nhãn được escape để XML vẫn hợp lệ."""
            text = path.read_text(encoding="utf-8")
            for path_, label in ((tmp, "&lt;tmp&gt;"), (Path.home(), "&lt;home&gt;")):
                for form in {str(path_), path_.as_posix(), str(path_.resolve()), path_.resolve().as_posix()}:
                    text = text.replace(form, label)
            path.write_text(text, encoding="utf-8")

        core = ci_matrix(tmp / "core")
        for case, candidate_name in CASES:
            candidate_path = FIXTURES / f"cp3/{candidate_name}.odcs.yaml"
            document = read_yaml(candidate_path)
            props = document["schema"][0]["properties"]
            database = tmp / f"{case}.duckdb"
            # DCC đi kèm DuckDB 1.4: ghi tệp theo định dạng tương thích v1.4.0.
            con = duckdb.connect(str(database), config={"storage_compatibility_version": "v1.4.0"})
            try:
                columns = ", ".join(f'"{p["name"]}" {DUCK_TYPES.get(p["logicalType"], "VARCHAR")}'
                                    for p in props)
                con.execute(f"CREATE TABLE {document['schema'][0]['name']} ({columns})")
                names = [p["name"] for p in props]
                con.executemany(
                    f"INSERT INTO {document['schema'][0]['name']} VALUES ({', '.join('?' * len(names))})",
                    [[row.get(name) for name in names] for row in rows])
            finally:
                con.close()
            document["servers"] = [{"server": "lab", "type": "duckdb", "database": database.as_posix(),
                                    "schema": "main"}]
            contract = tmp / f"{case}.odcs.yaml"
            contract.write_text(yaml.safe_dump(document, sort_keys=False, allow_unicode=True), encoding="utf-8")

            # JSON không bị rich cắt cột, nên đường dẫn còn nguyên để thay bằng <tmp>.
            breaking = dcc("breaking", base, contract, "--output-format", "json")
            junit = out / f"dcc_{case}.xml"
            ci = dcc("ci", contract, "--server", "lab", "--output-format", "junit", "--output", junit)
            if junit.is_file():
                scrub_file(junit)
            outcome = core[case]
            results.append({
                "case": case,
                "candidate": candidate_path.relative_to(ROOT).as_posix(),
                "core": outcome.decision,
                "core_reason": outcome.reason,
                "breaking_exit": breaking.returncode,
                "breaking_output": scrub_deep(_as_json(breaking.stdout.strip())),
                "ci_exit": ci.returncode,
                "ci_junit": junit.name,
                "ci_output": scrub((ci.stdout + ci.stderr).strip())[-2000:],
            })
    write_json(out / "dcc_parity.json", {"cases": results, "explanation": EXPLANATION})
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Chạy so chéo datacontract-cli")
    parser.add_argument("--out", type=Path, default=RESULTS / "stretch")
    run(parser.parse_args().out)
