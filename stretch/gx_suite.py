import os

from lib.db import STATUSES

os.environ.setdefault("GX_ANALYTICS_ENABLED", "false")


def check(rows):
    """Nhận các hàng mẫu trong phạm vi Q03–Q05.
    Trả success boolean của GX Checkpoint.
    Xét cả số tiền sai kiểu và khóa ghép.
    Hai hàng trùng một khóa tạo 1 nhóm lỗi.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch3 s20–s31.
    """
    import great_expectations as gx
    import great_expectations.expectations as gxe
    import pandas as pd

    # Giữ kiểu gốc của amount_vnd giống cờ amount_is_integer ở Q04: bool hay chuỗi đều sai kiểu.
    frame = pd.DataFrame([{
        "order_id": row.get("order_id"),
        "source_seq": row.get("source_seq"),
        "customer_id": row.get("customer_id"),
        "status": row.get("status"),
        "amount_is_integer": isinstance(row.get("amount_vnd"), int)
                             and not isinstance(row.get("amount_vnd"), bool),
        "amount_vnd": (float(row["amount_vnd"]) if isinstance(row.get("amount_vnd"), int)
                       and not isinstance(row.get("amount_vnd"), bool) else None),
    } for row in rows])

    context = gx.get_context(mode="ephemeral")
    source = context.data_sources.add_pandas("lab_rows")
    asset = source.add_dataframe_asset("scope")
    batch = asset.add_batch_definition_whole_dataframe("whole")
    suite = context.suites.add(gx.ExpectationSuite(name="orders_q03_q05"))
    for expectation in (
        # Q03 completeness: customer_id không NULL, không chỉ gồm ký tự trắng.
        gxe.ExpectColumnValuesToNotBeNull(column="customer_id"),
        gxe.ExpectColumnValuesToNotMatchRegex(column="customer_id", regex=r"^\s*$"),
        # Q04 validity: kiểu nguyên gốc, không NULL, không âm, status trong miền hợp đồng.
        gxe.ExpectColumnValuesToBeInSet(column="amount_is_integer", value_set=[True]),
        gxe.ExpectColumnValuesToNotBeNull(column="amount_vnd"),
        gxe.ExpectColumnValuesToBeBetween(column="amount_vnd", min_value=0),
        gxe.ExpectColumnValuesToNotBeNull(column="status"),
        gxe.ExpectColumnValuesToBeInSet(column="status", value_set=list(STATUSES)),
        # Q05 uniqueness: khóa ghép (order_id, source_seq) không lặp.
        gxe.ExpectCompoundColumnsToBeUnique(column_list=["order_id", "source_seq"]),
    ):
        suite.add_expectation(expectation)
    definition = context.validation_definitions.add(
        gx.ValidationDefinition(name="orders_q03_q05", data=batch, suite=suite))
    checkpoint = context.checkpoints.add(
        gx.Checkpoint(name="orders_q03_q05", validation_definitions=[definition]))
    result = checkpoint.run(batch_parameters={"dataframe": frame})
    return bool(result.success)
