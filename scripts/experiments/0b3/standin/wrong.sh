cat > /dev/null; echo '{"type":"standin","step":"start"}'; sleep 6
sed -i 's/    return \[share\] \* people/    return [share] * (people - 1) + [total_cents - share * (people - 1)]/' tabsplit/split.py; pytest -q | tail -1
