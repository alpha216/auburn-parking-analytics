#!/bin/sh
# The crawler (start.py) now runs in Docker as the "crawler" service of
# ~/parking-docker/compose.yaml. Do not start it with nohup: two copies
# would run side by side.
echo "start.py now runs in Docker. Use:"
echo "  cd ~/parking-docker && sudo docker compose up -d crawler"
echo "  sudo docker compose logs -f crawler"
exit 1
