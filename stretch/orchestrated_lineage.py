"""S11: lineage cấp orchestrator. Mô phỏng sự kiện mà provider OpenLineage của Airflow 3 phát ra.

Một DAG run có job tên dag_id, jobType DAG. Mỗi task có job tên "{dag_id}.{task_id}", jobType TASK,
và facet parent trỏ về DAG run (root cũng là DAG run). Nhờ đó Marquez/DataHub nối task với DAG.
Hằng số và hàm kiểm nằm ở stretch/ol_facets.py; runId dùng lib.clock.run_id(batch, job).
"""
from collections import defaultdict
from datetime import timedelta

from lib.clock import parse_utc, run_id
from lib.runevent import dataset, to_wire
from lib.types import DatasetRef, RunContext
from stretch.ol_facets import JOB_TYPE_SCHEMA, NAMESPACE, PARENT_SCHEMA, PRODUCER


def _job_type(kind: str) -> dict:
    return {"_producer": PRODUCER, "_schemaURL": f"{JOB_TYPE_SCHEMA}#/$defs/JobTypeJobFacet",
            "processingType": "BATCH", "integration": "AIRFLOW", "jobType": kind}


def _parent(dag_id: str, dag_run: str) -> dict:
    job = {"namespace": NAMESPACE, "name": dag_id}
    return {"_producer": PRODUCER, "_schemaURL": f"{PARENT_SCHEMA}#/$defs/ParentRunFacet",
            "run": {"runId": dag_run}, "job": dict(job),
            "root": {"run": {"runId": dag_run}, "job": dict(job)}}


def _refs(names: list) -> list:
    return [dataset(DatasetRef(NAMESPACE, name)) for name in names]



def dag_run_events(dag_id: str, logical_date: str, tasks: list, failed_task: str | None = None) -> list:
    """Nhận dag_id, logical_date UTC dạng "...Z", danh sách task theo thứ tự chạy
    [{"task_id", "inputs": [tên dataset], "outputs": [tên dataset]}] và task lỗi (nếu có).
    Trả danh sách RunEvent 2-0-2 theo thứ tự thời gian:
    DAG START, rồi mỗi task START và COMPLETE (task lỗi phát FAIL, các task sau không chạy),
    cuối cùng DAG COMPLETE hoặc FAIL.

    Quy ước:
    - batch = "{dag_id}/{logical_date}"; runId = run_id(batch, tên job).
    - eventTime = logical_date + i giây, i là chỉ số sự kiện trong danh sách (0, 1, 2, ...).
    - job.facets.jobType: processingType "BATCH", integration "AIRFLOW", jobType "DAG" hoặc "TASK".
    - Sự kiện task có run.facets.parent: run.runId và job của DAG, root cũng trỏ về DAG run.
    - Dataset dùng namespace NAMESPACE, facets rỗng. Sự kiện DAG không có inputs/outputs.
    Mọi facet có _producer = PRODUCER và _schemaURL đúng phiên bản. validate_full phải qua.

    Khi bị kẹt, xem docs/STRETCH.md mục S11 và tài liệu Airflow OpenLineage "Job hierarchy".
    """
    start = parse_utc(logical_date)
    batch = f"{dag_id}/{logical_date}"
    dag_run = run_id(batch, dag_id)
    events: list = []

    def emit(job: str, run: str, event_type: str, kind: str, inputs=(), outputs=(), parent=False):
        context = RunContext(run, job, start + timedelta(seconds=len(events)))
        event = to_wire(context, event_type, _refs(list(inputs)), _refs(list(outputs)))
        event["job"]["facets"]["jobType"] = _job_type(kind)
        if parent:
            event["run"]["facets"]["parent"] = _parent(dag_id, dag_run)
        events.append(event)

    emit(dag_id, dag_run, "START", "DAG")
    failed = False
    for task in tasks:
        job = f"{dag_id}.{task['task_id']}"
        task_run = run_id(batch, job)
        emit(job, task_run, "START", "TASK", task["inputs"], parent=True)
        if task["task_id"] == failed_task:
            emit(job, task_run, "FAIL", "TASK", task["inputs"], parent=True)
            failed = True
            break  # task lỗi: các task sau không chạy
        emit(job, task_run, "COMPLETE", "TASK", task["inputs"], task["outputs"], parent=True)
    emit(dag_id, dag_run, "FAIL" if failed else "COMPLETE", "DAG")
    return events


def derive_task_graph(events: list) -> list:
    """Nhận danh sách sự kiện do dag_run_events tạo.
    Chỉ xét sự kiện COMPLETE của task (có facet parent). Một cạnh nối task A → task B khi một output
    của A là input của B và cả hai cùng DAG run. Trả [{"upstream", "downstream", "dataset"}]
    với upstream/downstream là tên job, sắp theo (upstream, downstream, dataset).
    """
    by_dag = defaultdict(list)
    for event in events:
        parent = event.get("run", {}).get("facets", {}).get("parent")
        if event.get("eventType") == "COMPLETE" and parent:
            by_dag[parent["run"]["runId"]].append(event)
    edges = set()
    for completed in by_dag.values():
        for up in completed:
            outputs = {d["name"] for d in up.get("outputs") or []}
            for down in completed:
                if down is up:
                    continue
                for name in outputs & {d["name"] for d in down.get("inputs") or []}:
                    edges.add((up["job"]["name"], down["job"]["name"], name))
    return [{"upstream": u, "downstream": d, "dataset": n} for u, d, n in sorted(edges)]
