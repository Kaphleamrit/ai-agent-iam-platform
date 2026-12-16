package agent_iam
import rego.v1

# Change this version whenever policy semantics change: approvals bind to this value.
policy_version := "2026-12-15.1"

default verdict := {"decision": "deny", "reason": "invalid_context"}

valid if {
    is_string(input.agent.id)
    input.agent.role == "reader"
    input.agent.department in {"finance", "hr", "support"}
    input.resource.department in {"finance", "hr", "support"}
    input.resource.classification in {"internal", "restricted"}
    is_boolean(input.agent.enabled)
    input.action in {"read", "export"}
}

verdict := {"decision": "deny", "reason": "agent_disabled"} if {
    valid
    not input.agent.enabled
} else := {"decision": "deny", "reason": "department_mismatch"} if {
    valid
    input.agent.enabled
    input.agent.department != input.resource.department
} else := {"decision": "review_required", "reason": "sensitive_operation"} if {
    valid
    input.agent.enabled
    input.agent.department == input.resource.department
    sensitive
} else := {"decision": "allow", "reason": "department_read"} if {
    valid
    input.agent.enabled
    input.agent.department == input.resource.department
    not sensitive
}

sensitive if input.resource.classification == "restricted"
sensitive if input.action == "export"

decision := object.union(verdict, {"policy_version": policy_version})
