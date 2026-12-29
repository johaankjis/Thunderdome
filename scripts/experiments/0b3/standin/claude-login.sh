cat > /dev/null; cat <<'E'
{"type": "system", "subtype": "api_retry", "attempt": 0, "max_retries": 0, "retry_delay_ms": 252, "error_status": 401, "error": "authentication_failed"}
{"type": "system", "subtype": "api_retry", "attempt": 0, "max_retries": 0, "retry_delay_ms": 309, "error_status": 401, "error": "authentication_failed"}
{"type": "assistant", "error": "authentication_failed", "message": {"model": "<synthetic>", "content": [{"type": "text", "text": "Failed to authenticate. API Error: 401 OAuth access token is invalid."}]}}
{"type": "result", "subtype": "success", "is_error": true, "api_error_status": 401, "modelUsage": {}, "result": "Failed to authenticate. API Error: 401 OAuth access token is invalid."}
E
exit 1
