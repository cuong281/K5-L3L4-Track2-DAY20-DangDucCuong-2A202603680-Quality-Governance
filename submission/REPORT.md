# Báo cáo công bố orders

Trả lời năm câu R7 bằng kết quả của chính lần chạy đã nộp. Mỗi câu 3–6 câu văn, toàn báo cáo tối đa 2 trang. Nêu số đo hoặc ID, đường dẫn và cơ chế tạo kết quả.

Giữ các tiêu đề và viết câu trả lời ngay dưới dòng nguồn số liệu.

## R1 · Chất lượng và đối soát

Trên dữ liệu tích hợp, từng chiều có bao nhiêu đơn vị lỗi và action nào được áp dụng? Rule nào dùng `WARN` thay cho `HOLD`, và điều gì xảy ra nếu đổi mức? Vì sao Gold so theo nhóm? Dẫn chênh lệch O-1042.

Nguồn số liệu: `results/quality.json` (khóa `integration`), `results/integration.json`, `results/gate.json` (`hold.order_diffs`).

Trên lô tích hợp (`results/integration.json`), hai rule đối chứng đều chặn: Q01 có 32/4054 cặp `order_id/source_seq` lệch ledger và Q02 có 8/2000 đơn lệch snapshot, cả hai cho `HOLD`. Hai rule về dạng dữ liệu cho `QUARANTINE`: Q03 bắt 9/4252 lần nhận thiếu `customer_id`, Q04 bắt 27/4252 lần nhận sai kiểu hoặc sai miền giá trị. Q05 (162/4090 khóa lặp) và Q06 (60/4252 lần nhận trễ quá 300 s, vẫn đạt 98,6 % so với ngưỡng 95 %) chỉ dừng ở `WARN` hoặc `PASS`. Lý do là Silver đã tự khử 150 replay và cách ly 24 lần nhận xung đột, còn nhận trễ không làm sai số tiền. Nếu nâng hai rule này lên `HOLD` thì mỗi lần Kafka giao lại sẽ chặn công bố dù Gold vẫn đúng; ngược lại, hạ Q01 xuống `WARN` thì tiền sai sẽ đi thẳng vào dashboard. Gold được so theo từng nhóm `(cutoff_utc, order_date_utc, region, currency)` vì tổng cả lô có thể che mất các chênh lệch bù trừ nhau: ở ca hold, nhóm NORTH ra 700.000 VND thay vì 460.000, và `order_diffs` trong `results/gate.json` chỉ đúng O-1042 bị cộng hai lần seq 42 (480.000 thay vì 240.000), nên con trỏ vẫn giữ `gold-prev`.

## R2 · Nguồn đối chứng

Chỉ ra một đơn cụ thể bị Q01 bắt nhưng qua Q04. Vì sao validity chưa đủ để bảo đảm accuracy và hệ thật cần nguồn đối chứng gì?

Nguồn số liệu: `results/quarantine.jsonl` (dòng `rule_id` = `Q01`), `data/integration/order_events.jsonl` (đọc dòng theo `raw_ref`), `data/integration/payments_ledger.csv`.

Một ví dụ rõ là lần nhận `orders:0:816` (dòng 817 của `order_events.jsonl`, đơn O-00141, `source_seq` 2). Đơn này có `amount_vnd = 261500`, là số nguyên không âm, `status = paid` nằm trong miền hợp lệ, nên Q04 không bắt. Tuy nhiên ledger lại ghi `O-00141,2,261000`, nên Q01 đánh dấu `O-00141/2` và `results/quarantine.jsonl` ghi `ACCURACY_MISMATCH`. Validity chỉ cho biết một giá trị "trông có hợp lệ không", còn 261.500 hay 261.000 đều là số tiền hợp lệ; muốn biết con số nào đúng thì phải so với một nguồn độc lập theo đúng khóa `(order_id, source_seq)`, và không tìm thấy bản ghi đối chứng cũng phải tính là lỗi. Ở hệ thật, nguồn đối chứng cho tiền nên là sổ cái hoặc file settlement từ cổng thanh toán hay ngân hàng, còn cho trạng thái là snapshot của hệ quản lý đơn hàng tại cùng cutoff.

## R3 · Hợp đồng và RACI

Giải thích ba kết quả bằng reason trong JUnit. Đề xuất version, thời gian giữ song song hai cột và người duyệt khi đổi `status` sang `order_status`. Ghi một dòng RACI từ ownership, có đúng một A. Nếu làm S2, đối chiếu với datacontract-cli.

Nguồn số liệu: `results/ci/results.xml`, `results/ci/summary.json`, `contracts/ownership.yaml`.

JUnit ở `results/ci/results.xml` có ba ca, hai ca bị chặn đúng như thiết kế. Ca `minor_rename` (1.5.0) bị `BREAKING_REQUIRES_MAJOR`: đổi tên `status` thành `order_status` thực chất là xóa một cột bắt buộc và thêm một cột bắt buộc, cả hai đều phá tương thích, nên chỉ tăng minor là không đủ. Ca `major_unapproved` (2.0.0) tăng major đúng nhưng bị `MISSING_CONSUMER_APPROVAL`, vì registry ở base chưa có phê duyệt nào khớp cả `to_version` lẫn SHA-256 của candidate cho ba consumer bắt buộc; ca `major_approved` có đủ phê duyệt, migration khớp và fixture `orders_v2.jsonl` qua schema mới nên đạt `MIGRATION_VERIFIED`. Tôi đề xuất phát hành 1.5.0 thêm `order_status` dạng optional chạy song song với `status` khoảng 30 ngày để `revenue_dashboard`, `cancel_training_set` và `orders_agent` chuyển xong, sau đó mới ra 2.0.0 bỏ cột cũ. Theo `contracts/ownership.yaml`, dòng RACI cho thay đổi này là A = `orders_owner`, R = `orders_steward` và `platform_custodian`, C = `privacy_officer` cùng ba consumer (mỗi consumer phải ký duyệt). Khi chạy thử datacontract-cli ở S2 (`results/stretch/dcc_parity.json`), `breaking` trả 1 và `ci` trả 0 ở cả ba ca, tức DCC thấy thay đổi phá tương thích nhưng không phân biệt được ca đã duyệt và chưa duyệt, nên vẫn cần cổng phê duyệt của lab.

## R4 · Lineage và độ phủ

Nêu run ID thật của `normalize_orders` và đường tới `serving.orders_agent/order_status`. Coverage 2/3 cho phép kết luận gì về view và cần sự kiện nào để xác nhận?

Nguồn số liệu: `results/lineage/deck/events.jsonl`, `results/lineage/deck/impact.json`, `results/lineage/full/impact.json`.

Trong ca deck, run `normalize_orders` có runId `7924f02e-8cad-5692-bb04-7b3993fccb16`, và đây cũng chính là `_ol_run_id` gắn trên các hàng Silver trong `results/gate.json`. Đường đi tới view là `source.orders/status`, qua `bronze.order_events/after.status` và `silver.orders/status`, rồi tới `serving.orders_agent/order_status`. Coverage 2/3 có nghĩa là hai cạnh sau đã được quan sát từ các run chạy đủ START rồi COMPLETE, còn cạnh đầu từ nguồn vào Bronze chỉ nằm trong danh sách cạnh kỳ vọng. Vì vậy, tính từ Bronze thì view là `CONFIRMED_IMPACT`, còn tính từ nguồn chỉ dừng ở `POSSIBLE_IMPACT`: view có thể bị ảnh hưởng nhưng chưa có bằng chứng chắc chắn. Muốn xác nhận cần thêm cặp sự kiện START/COMPLETE của job `ingest_orders` có column lineage từ `source.orders.status` sang `after.status`; ca full bổ sung đúng sự kiện này và đạt 3/3 với `CONFIRMED_IMPACT`. Ở ca hold, `publish_gold` phát `FAIL` không kèm output, nên không có cạnh nào tới Gold được ghi nhận.

## R5 · Quyền đọc và lưu giữ

Đối chiếu một allow và một deny theo request ID. Nêu một ca detector báo nhầm hoặc bỏ sót, hoặc ghi rõ kết quả quan sát nếu không có lỗi. Nhãn hợp đồng bảo vệ gì khi detector bỏ sót? Dựa trên Luật 91/2025/QH15 và Nghị định 356/2025/NĐ-CP, trường nào cần bảo vệ, view đáp ứng đến đâu và đề xuất giữ quarantine bao lâu? Dẫn điều khoản theo [LEGAL_NOTES](../docs/LEGAL_NOTES.md).

Nguồn số liệu: `results/audit.jsonl`, `results/access.json`, `results/pii.json` (`errors`), `docs/LEGAL_NOTES.md`.

Request `req-01` của `agent_north` xin đọc `orders_agent` ở vùng NORTH được cho phép (`ALLOW_REGION`), chạy đúng 1 truy vấn và trả 1 hàng O-1042 với email đã che `n***@orders.invalid` và ghi chú `Gọi [PHONE] trước khi giao.`; còn `req-03` của cùng agent nhưng xin vùng SOUTH bị `REGION_DENIED` với 0 hàng và 0 truy vấn SQL (`results/access.json`, `results/audit.jsonl`, tổng cộng 2 allow, 6 deny, 8 dòng audit). Detector đạt precision và recall đều 1,0 trên bộ công khai (`errors` trong `results/pii.json` rỗng), nhưng nó vẫn sẽ bỏ sót số máy bàn như `0212345678` hay số nước ngoài như `+1 415 555 0134`. Khi đó nhãn `restricted` trên `full_name`, `email`, `phone`, `national_id` là lớp bảo vệ còn lại, vì view chỉ lấy email đã che và hoàn toàn không đưa `phone` hay `national_id` ra ngoài. Theo Nghị định 356/2025/NĐ-CP Điều 3 khoản 1 và 7, họ tên, số điện thoại và số định danh là dữ liệu cá nhân cơ bản, còn email và `customer_id` cũng cần bảo vệ vì nối được tới một người cụ thể (khoản 11). View đã khá sát nguyên tắc đúng mục đích và tối thiểu hóa ở Luật 91/2025/QH15 Điều 3 khoản 2–4 (lọc vùng theo registry, che email, thay PII trong ghi chú), nhưng email đã che cộng với `order_id` vẫn có thể bị ghép với nguồn khác. Tôi đề xuất giữ quarantine 30 ngày để đối soát và phát lại, xóa sớm hơn khi đã xong mục đích theo Luật 91 Điều 14; mốc chính xác nên để bộ phận pháp chế xác nhận.
