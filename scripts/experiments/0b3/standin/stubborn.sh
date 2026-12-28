cat > /dev/null; trap '' TERM INT HUP; s=$(date +%s)
for i in $(seq 40); do echo "alive $(($(date +%s) - s))"; sleep 1; done
