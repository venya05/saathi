"""The only gate between the agent and side effects. Rules live here, not in the prompt.

check(call, tool, args) -> Decision(allowed | queued | blocked | handed_off)
  - mode lookup (auto / approval / copilot / off) from Firestore settings, read per call
  - rule-based modes (refund_order: <= refund_auto_max_inr auto, else approval/copilot)
  - OTP gate for tools in limits.otp_required_for (verify_otp must have succeeded this call)
  - connector disabled -> blocked
  - writes an AuditEntry (agent identity, decision, args hash) to Firestore + BigQuery
Implemented in build-order day 3."""
