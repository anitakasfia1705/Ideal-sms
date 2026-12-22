"""python manage.py backup_db            make a backup now
python manage.py backup_db --daily    for a scheduler: at most one a day, old automatic ones removed"""
from django.core.management.base import BaseCommand, CommandError

from sms import backup


class Command(BaseCommand):
    help = "Back up the database and photos to one zip file."

    def add_arguments(self, parser):
        parser.add_argument("--daily", action="store_true", help="Make today's automatic backup if it does not exist yet")

    def handle(self, *args, **opts):
        try:
            path = backup.make_daily() if opts["daily"] else backup.create()
        except backup.BackupError as e:
            raise CommandError(str(e)) from None
        self.stdout.write(self.style.SUCCESS(f"Backup saved: {path}") if path else "Today's backup already exists.")
