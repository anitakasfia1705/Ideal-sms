"""python manage.py restore_db path/to/school-backup-....zip   (stop the site first)"""
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from sms import backup, history


class Command(BaseCommand):
    help = "Replace all data with a backup. The current data is backed up first."

    def add_arguments(self, parser):
        parser.add_argument("file")
        parser.add_argument("--yes", action="store_true", help="Do not ask for confirmation")

    def handle(self, *args, **opts):
        path = Path(opts["file"])
        if not path.is_file():
            raise CommandError(f"File not found: {path}")
        if not opts["yes"] and input("This replaces ALL current data. Type 'restore' to continue: ").strip() != "restore":
            self.stdout.write("Nothing was changed.")
            return
        try:
            safety = backup.restore(path)
        except backup.BackupError as e:
            raise CommandError(str(e)) from None
        history.write("restored", "Backup", path.name)
        self.stdout.write(self.style.SUCCESS(f"Restored. The data from before is in {safety}"))
