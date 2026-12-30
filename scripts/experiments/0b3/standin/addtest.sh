cat > /dev/null
echo '{"type":"standin","step":"start"}'
sleep 6
python3 - <<'PY'
p = "tabsplit/split.py"
with open(p) as source:
    text = source.read()
text = text.replace(
    "share = total_cents // people\n    return [share] * people",
    "share, extra = divmod(total_cents, people)\n    return [share + 1] * extra + [share] * (people - extra)",
)
with open(p, "w") as source:
    source.write(text)
PY
cat > tests/test_remainder.py <<'PY'
from tabsplit import split_evenly


def test_remainder_distributes_one_extra_cent_to_each_of_the_first_people():
    assert split_evenly(8, 3) == [3, 3, 2]
PY
pytest -q | tail -1
echo '{"type":"standin","step":"done"}'
