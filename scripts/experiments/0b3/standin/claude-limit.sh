cat > /dev/null; cat <<'E'
{"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": 1798522616, "rateLimitType": "five_hour", "isUsingOverage": false}}
{"type": "assistant", "error": "rate_limit", "message": {"model": "<synthetic>", "content": [{"type": "text", "text": "You've hit your session limit · resets 5:36am (UTC)"}]}}
{"type": "result", "subtype": "success", "is_error": true, "api_error_status": 429, "modelUsage": {}, "result": "You've hit your session limit · resets 5:36am (UTC)"}
E
exit 1
