cat > /dev/null; echo '{"type":"standin","step":"start"}'; sleep 6
python3 - <<'P'
p='tabsplit/split.py'; s=open(p).read()
s=s.replace("share = total_cents // people\n    return [share] * people","share, extra = divmod(total_cents, people)\n    return [share + 1] * extra + [share] * (people - extra)")
open(p,'w').write(s)
P
pytest -q | tail -1; echo '{"type":"standin","step":"done"}'
