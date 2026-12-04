package orders_authz

import rego.v1

# Từ chối mặc định: chỉ cho phép khi mọi điều kiện của PDP đều đạt.
default allow := false

# Principal chỉ được tin khi lấy từ registry (input.principal) và khớp danh tính trong request.
trusted := input.principal if is_object(input.principal)

known if trusted.principal_id == input.request.principal_id

# Vùng cấp lấy từ registry; request chỉ được khai đúng vùng đó.
region_ok if {
	is_string(trusted.region)
	trusted.region != ""
	input.request.region == trusted.region
}

# Mã lý do theo đúng thứ tự trong docs/POLICY.md.
reason := "UNKNOWN_PRINCIPAL" if {
	not known
} else := "ROLE_DENIED" if {
	trusted.role != "agent"
} else := "ACTION_DENIED" if {
	input.request.action != "read"
} else := "RESOURCE_DENIED" if {
	input.request.resource != "orders_agent"
} else := "REGION_DENIED" if {
	not region_ok
} else := "ALLOW_REGION"

allow if reason == "ALLOW_REGION"

# Chỉ lộ vùng tin cậy khi quyết định là cho phép.
region := trusted.region if allow
