cat > /dev/null; cat <<'E'
{"type": "thread.started"}
{"type": "turn.started"}
{"type": "error", "message": "You’ve hit your usage limit. Upgrade to Pro (https://chatgpt.com/explore/pro), visit https://chatgpt.com/codex/settings/usage to purchase more credits or try again at 5:37 AM."}
{"type": "turn.failed", "error": {"message": "You’ve hit your usage limit. Upgrade to Pro (https://chatgpt.com/explore/pro), visit https://chatgpt.com/codex/settings/usage to purchase more credits or try again at 5:37 AM."}}
E
exit 1
