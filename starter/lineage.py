from collections import defaultdict, deque
from datetime import datetime

from lib.runevent import column_lineage_facet, dataset, to_wire
from lib.types import ColumnEdge, ColumnRef, DatasetRef, ImpactResult, RunContext


def reachable(origin: ColumnRef, edges: set[ColumnEdge]) -> dict[ColumnRef, list[ColumnRef]]:
    """Cấp sẵn: duyệt theo chiều rộng, trả {cột tới được: đường đi từ origin}, kể cả origin."""
    neighbors = defaultdict(list)
    for edge in sorted(edges):
        neighbors[edge.source].append(edge.target)
    visited = {origin: [origin]}
    queue = deque([origin])
    while queue:
        node = queue.popleft()
        for child in neighbors[node]:
            if child not in visited:
                visited[child] = visited[node] + [child]
                queue.append(child)
    return visited


def build_run_event(context: RunContext, event_type: str, inputs: list[DatasetRef],
                    outputs: list[DatasetRef], column_edges: list[ColumnEdge]) -> dict:
    """Nhận ngữ cảnh run, loại sự kiện, danh sách dataset vào, ra và cạnh cấp cột.
    Trả đối tượng RunEvent hợp lệ theo schema OpenLineage kèm facet thích hợp.
    FAIL và START không công bố output thành công. Dataset thiếu version bỏ qua facet version.
    Một job thành công có 2 sự kiện chung runId, START và COMPLETE, với input có thể mang delta:14.
    Helper: dataset(ref) hoặc dataset(ref, column_lineage_facet(ref, column_edges)) và
    to_wire(context, event_type, inputs, outputs). dataset tự thêm facet version khi ref.version có giá trị.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch5 s45–s58, Ch7 s75–s77 và s96.
    """
    if event_type not in {"START", "COMPLETE", "FAIL"}:
        raise ValueError("Loại sự kiện lineage chưa được hỗ trợ")
    sources = [dataset(ref) for ref in sorted(inputs)]
    # Chỉ COMPLETE mới công bố output; START chưa có gì, FAIL thì output không được tạo.
    targets = []
    if event_type == "COMPLETE":
        targets = [dataset(ref, column_lineage_facet(ref, column_edges)) for ref in sorted(outputs)]
    return to_wire(context, event_type, sources, targets)


def _key(ref: ColumnRef) -> str:
    return f"{ref.name}/{ref.field}"


def _completed_runs(events: list[dict], run_ids: set[str]) -> list[dict]:
    """Giữ sự kiện COMPLETE của các run thuộc lô có đúng START rồi COMPLETE cùng job."""
    runs: dict[str, list[dict]] = defaultdict(list)
    for event in events:
        run_id = event.get("run", {}).get("runId")
        if run_id in run_ids:
            runs[run_id].append(event)
    completed = []
    for run_id in sorted(runs):
        try:
            items = sorted(runs[run_id], key=lambda e: datetime.fromisoformat(
                str(e.get("eventTime")).replace("Z", "+00:00")))
        except ValueError:
            continue
        if [e.get("eventType") for e in items] != ["START", "COMPLETE"]:
            continue
        jobs = {(e.get("job", {}).get("namespace"), e.get("job", {}).get("name")) for e in items}
        if len(jobs) != 1:
            continue
        completed.append(items[1])
    return completed


def trace_impact(events: list[dict], origin: ColumnRef, run_ids: set[str],
                 expected_edges: set[ColumnEdge]) -> ImpactResult:
    """Nhận RunEvent, cột gốc, tập runId của lô và tập cạnh kỳ vọng.
    Trả ImpactResult(coverage, observed_edges, impacts, paths):
    coverage là chuỗi "n/m"; observed_edges là danh sách ColumnEdge không trùng, đã sắp xếp;
    impacts là {"serving.orders_agent/order_status": "CONFIRMED_IMPACT" hoặc "POSSIBLE_IMPACT"},
    khóa dạng "<dataset>/<field>", không gồm origin; paths cùng khóa, giá trị là list[ColumnRef].
    Hàm reachable ở trên đã cấp phần duyệt đồ thị.
    Bỏ run thiếu terminal thành công. Đồ thị có thể lặp cạnh hoặc có chu trình.
    Quan sát 2 trong 3 cạnh kỳ vọng cho độ phủ 2/3. Đường phụ thuộc cạnh thiếu chỉ có thể là POSSIBLE_IMPACT.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch5 s45–s58, Ch7 s75–s77 và s96.
    """
    observed: set[ColumnEdge] = set()
    for event in _completed_runs(events, run_ids):
        for output in event.get("outputs") or []:
            facet = (output.get("facets") or {}).get("columnLineage") or {}
            for field, spec in (facet.get("fields") or {}).items():
                target = ColumnRef(output["namespace"], output["name"], field)
                for source in spec.get("inputFields") or []:
                    observed.add(ColumnEdge(
                        ColumnRef(source["namespace"], source["name"], source["field"]), target))

    seen = len(expected_edges & observed)
    coverage = f"{seen}/{len(expected_edges)}"

    confirmed = reachable(origin, observed)
    possible = reachable(origin, observed | expected_edges)
    impacts: dict[str, str] = {}
    paths: dict[str, list[ColumnRef]] = {}
    for column in sorted(possible):
        if column == origin:
            continue
        key = _key(column)
        if column in confirmed:
            impacts[key] = "CONFIRMED_IMPACT"
            paths[key] = confirmed[column]
        else:
            impacts[key] = "POSSIBLE_IMPACT"
            paths[key] = possible[column]
    return ImpactResult(coverage, sorted(observed), impacts, paths)
