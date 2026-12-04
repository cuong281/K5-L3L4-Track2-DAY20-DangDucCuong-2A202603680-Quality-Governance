"""S13: xuất kết quả chất lượng thành metric Prometheus (Track 5 / Module 6: Prometheus + Grafana).

Job batch không sống đủ lâu để Prometheus scrape, nên mẫu chuẩn là đẩy lên Pushgateway
rồi Prometheus scrape Pushgateway với honor_labels: true. Bài này viết định dạng text exposition
bằng tay để hiểu nó; khi làm thật có thể dùng prometheus-client (CollectorRegistry + push_to_gateway).
"""
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from lib.clock import parse_utc


ACTION_LEVEL = {"PASS": 0, "WARN": 1, "QUARANTINE": 2, "HOLD": 3}


def render_metrics(rules: list, batch_action: str, finished_at: str) -> str:
    """Nhận kết quả luật [{"rule_id", "dimension", "pass_rate" (0–100 hoặc None), "eligible_count"}],
    hành động của batch (PASS/WARN/QUARANTINE/HOLD) và mốc kết thúc UTC "...Z".
    Trả văn bản text exposition 0.0.4, mỗi họ metric có dòng # HELP và # TYPE gauge:
    - n20_quality_rule_pass_ratio{dimension,rule_id}: pass_rate / 100, làm tròn 4 chữ số.
      Luật có pass_rate None (không có hàng đủ điều kiện) thì bỏ qua, không phát NaN.
    - n20_quality_rule_eligible_rows{dimension,rule_id}: eligible_count (mọi luật).
    - n20_quality_batch_action_level: theo ACTION_LEVEL.
    - n20_quality_last_success_timestamp_seconds: epoch giây của finished_at, chỉ khi batch PASS hoặc WARN.
    Nhãn sắp theo tên; giá trị nhãn thoát \\ thành \\\\, " thành \\" và xuống dòng thành \\n.
    Mẫu trong cùng họ sắp theo rule_id. Văn bản kết thúc bằng một ký tự xuống dòng.
    """
    if batch_action not in ACTION_LEVEL:
        raise ValueError(f"Hành động batch lạ: {batch_action}")

    def escape(value) -> str:
        return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")

    def labels(rule) -> str:
        pairs = sorted({"dimension": rule["dimension"], "rule_id": rule["rule_id"]}.items())
        return "{" + ",".join(f'{k}="{escape(v)}"' for k, v in pairs) + "}"

    ordered = sorted(rules, key=lambda r: str(r["rule_id"]))
    lines: list[str] = []

    def family(name: str, help_text: str, samples: list[str]) -> None:
        lines.extend([f"# HELP {name} {help_text}", f"# TYPE {name} gauge", *samples])

    family("n20_quality_rule_pass_ratio", "Tỷ lệ đơn vị đạt của luật chất lượng (0-1).",
           [f"n20_quality_rule_pass_ratio{labels(r)} {round(r['pass_rate'] / 100, 4)}"
            for r in ordered if r.get("pass_rate") is not None])
    family("n20_quality_rule_eligible_rows", "Số đơn vị đủ điều kiện của luật chất lượng.",
           [f"n20_quality_rule_eligible_rows{labels(r)} {int(r['eligible_count'])}" for r in ordered])
    family("n20_quality_batch_action_level", "Mức hành động của batch: 0 PASS, 1 WARN, 2 QUARANTINE, 3 HOLD.",
           [f"n20_quality_batch_action_level {ACTION_LEVEL[batch_action]}"])
    if batch_action in ("PASS", "WARN"):
        epoch = int(parse_utc(finished_at).timestamp())
        family("n20_quality_last_success_timestamp_seconds",
               "Epoch giây của lần batch chất lượng thành công gần nhất.",
               [f"n20_quality_last_success_timestamp_seconds {epoch}"])
    return "\n".join(lines) + "\n"


def push_metrics(text: str, gateway_url: str, job: str = "n20_quality") -> int:
    """Tùy chọn, cần Pushgateway (compose profile obs). Gửi PUT {gateway_url}/metrics/job/{job}
    với Content-Type "text/plain; version=0.0.4". Trả mã HTTP. Chỉ chạy với địa chỉ 127.0.0.1.
    """
    parsed = urlparse(gateway_url)
    if parsed.scheme != "http" or parsed.hostname != "127.0.0.1":
        raise ValueError("Chỉ đẩy metric tới Pushgateway ở http://127.0.0.1")
    request = Request(f"{gateway_url.rstrip('/')}/metrics/job/{job}", data=text.encode("utf-8"),
                      method="PUT", headers={"Content-Type": "text/plain; version=0.0.4"})
    with urlopen(request, timeout=10) as response:
        return response.status
