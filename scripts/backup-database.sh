#!/usr/bin/env bash
set -euo pipefail
BACKUP_DIR="$HOME/db-backups/devops_project"
mkdir -p "$BACKUP_DIR"
BACKUP_FILE="$BACKUP_DIR/student_records_$(date +%Y%m%d_%H%M%S).dump"
pg_dump -h 127.0.0.1 -U student_app -d student_records -W -Fc -f "$BACKUP_FILE"
echo "Backup saved to $BACKUP_FILE"
