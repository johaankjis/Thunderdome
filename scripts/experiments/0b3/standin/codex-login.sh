cat > /dev/null; cat <<'E'
{"type": "thread.started"}
{"type": "turn.started"}
{"type": "error", "message": "Reconnecting... 1/5 (unexpected status 401 Unauthorized: bad token, url: http://127.0.0.1:9911/v1/responses)"}
{"type": "error", "message": "Reconnecting... 2/5 (unexpected status 401 Unauthorized: bad token, url: http://127.0.0.1:9911/v1/responses)"}
{"type": "error", "message": "Reconnecting... 3/5 (unexpected status 401 Unauthorized: bad token, url: http://127.0.0.1:9911/v1/responses)"}
{"type": "error", "message": "Reconnecting... 4/5 (unexpected status 401 Unauthorized: bad token, url: http://127.0.0.1:9911/v1/responses)"}
{"type": "error", "message": "Reconnecting... 5/5 (unexpected status 401 Unauthorized: bad token, url: http://127.0.0.1:9911/v1/responses)"}
{"type": "error", "message": "unexpected status 401 Unauthorized: bad token, url: http://127.0.0.1:9911/v1/responses"}
{"type": "turn.failed", "error": {"message": "unexpected status 401 Unauthorized: bad token, url: http://127.0.0.1:9911/v1/responses"}}
E
exit 1
