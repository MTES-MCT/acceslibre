import logging
import time
from datetime import date, datetime, timezone

import schedule
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import connection

from erp.management.commands.outscraper_acquisition import QUERIES as outscraper_queries
from erp.models import Commune
from erp.provider import locations
from erp.provider.departements import DEPARTEMENTS

logger = logging.getLogger(__name__)

INTERVAL_BETWEEN_2_ACQUISITIONS = 5  # minutes

SCRAPFLY_ACQUISITION_ENABLED = False


class Command(BaseCommand):
    tasks = []

    def add_arguments(self, parser):
        pass

    def handle(self, *args, **options):
        self.register_tasks()
        self.setup()
        self.start()

    def register_tasks(self, *args, **kwargs):
        if settings.DEBUG or settings.STAGING:
            print("No acquisition when DEBUG or STAGING is True")
            return

        def _increment_schedule(minute, hour, day):
            if minute >= 59:
                minute = 1
                hour += 1

            if hour >= 24:
                minute = hour = 1
                day += 1

            if day >= 28:
                minute = hour = day = 1
            minute += INTERVAL_BETWEEN_2_ACQUISITIONS
            return minute, hour, day

        # NOTE: ATM there is no way to launch a task at a given day in month, so, build a list of tasks to run, and
        # every min, check if we have a task to launch
        minute = hour = day = 1
        for term, activity in outscraper_queries:
            for num, data in DEPARTEMENTS.items():
                minute, hour, day = _increment_schedule(minute, hour, day)

                if any([str(num).startswith(x) for x in ["97", "98"]]):
                    # ignore DOM, no data for them
                    continue

                query = f"{term}, {data['nom']}"
                self.tasks.append(
                    {
                        "day": day,
                        "hour": hour,
                        "min": minute,
                        "command": "outscraper_acquisition",
                        "command_args": {"query": query, "activity": activity},
                    }
                )

        if SCRAPFLY_ACQUISITION_ENABLED:
            day += 1  # Do not reinit day, it will be done at the end of month, after above acquisition
            minute = hour = 1
            for commune in Commune.objects.filter(population__gte=10000):
                if "arrondissement" in commune.nom:
                    # ignore, will be managed while processing the whole city
                    continue

                minute, hour, day = _increment_schedule(minute, hour, day)

                self.tasks.append(
                    {
                        "day": day,
                        "hour": hour,
                        "min": minute,
                        "command": "scrapfly_acquisition",
                        "command_args": {"query": commune.nom},
                    }
                )

    def _acquisition(self):
        now = datetime.now(timezone.utc)
        for task in self.tasks:
            if task["day"] == now.day and task["hour"] == now.hour and task["min"] == now.minute:
                call_command(task["command"], **task["command_args"])

    def _refresh_locations(self):
        # NOTE: an exception must not go through, `schedule` would run the job again every second and block the others.
        try:
            if locations.is_refresh_day(date.today()) or not locations.is_loaded():
                call_command("refresh_locations")
        except Exception:
            logger.exception("Unable to refresh the communes and départements")

    def setup(self):
        schedule.every().day.at("04:00").do(call_command, "refresh_stats")
        schedule.every().day.at("03:35").do(call_command, "purge_obsolete_objects_in_base")
        schedule.every().day.at("03:55").do(call_command, "deleterevisions", keep=20, days=70)
        schedule.every(30).days.at("02:10").do(call_command, "import_dataset", "service_public")
        schedule.every(30).days.at("04:15").do(call_command, "data_grandlyon_acquisition")
        schedule.every().day.at("23:50").do(call_command, "sync_brevo")
        schedule.every(30).days.at("01:10").do(call_command, "update_municipalities", write=True)
        schedule.every().day.at("01:40").do(self._refresh_locations)
        schedule.every().day.at("02:30").do(call_command, "clean_S3_export_bucket")
        schedule.every().day.at("03:05").do(call_command, "export_XML_to_s3_daily")
        schedule.every().hour.do(call_command, "flush_widget_stats")

        if settings.STAGING:
            # Short QA delays in recette are expressed in minutes.
            schedule.every().minutes.do(call_command, "process_erp_transfer_requests")
        else:
            schedule.every().day.at("00:40").do(call_command, "export_to_datagouv")
            schedule.every(3).hours.do(call_command, "notify_changed_erps", hours=3)
            schedule.every().thursday.at("14:30").do(call_command, "notify_weekly_unpublished_erps")
            schedule.every().day.at("12:30").do(call_command, "notify_daily_draft")
            schedule.every().day.at("00:20").do(call_command, "process_erp_transfer_requests")

        schedule.every().minutes.do(self._acquisition)

    def start(self):
        while True:
            try:
                connection.close()  # close db connection, Django will open a new one to avoid already closed connections
                schedule.run_pending()
            except Exception as err:
                logger.exception("Exception in scheduler: %s", err)
            time.sleep(1)
