from io import StringIO

import pytest
import requests
import schedule
from django.core.management import CommandError, call_command
from freezegun import freeze_time

from erp.management.commands.start_scheduler import Command as Scheduler


class TestCommand:
    def test_success(self, mocker):
        mocker.patch("erp.provider.locations.refresh", return_value=(34969, 101))
        stdout = StringIO()

        call_command("refresh_locations", stdout=stdout)

        assert "34969 communes et 101 départements chargés dans Redis" in stdout.getvalue()

    def test_failure(self, mocker):
        mocker.patch("erp.provider.locations.refresh", side_effect=requests.Timeout("trop long"))

        with pytest.raises(CommandError, match="les données en cache sont inchangées : trop long"):
            call_command("refresh_locations")


class TestScheduler:
    @pytest.fixture
    def refresh(self, mocker):
        return mocker.patch("erp.provider.locations.refresh", return_value=(34969, 101))

    @pytest.mark.parametrize(
        "day, is_loaded, expected",
        [
            ("2026-12-15", True, 1),
            ("2026-12-16", True, 0),
            ("2026-12-16", False, 1),  # the cache has been emptied: do not wait for the next refresh day
        ],
    )
    def test_refresh_only_when_needed(self, mocker, refresh, day, is_loaded, expected):
        mocker.patch("erp.provider.locations.is_loaded", return_value=is_loaded)

        with freeze_time(f"{day} 01:40"):
            Scheduler()._refresh_locations()

        assert refresh.call_count == expected

    def test_failure_does_not_block_the_other_jobs(self, mocker, refresh):
        mocker.patch("erp.provider.locations.is_loaded", return_value=False)
        refresh.side_effect = requests.Timeout

        Scheduler()._refresh_locations()

        assert refresh.call_count == 1

    def test_job_is_registered(self):
        try:
            Scheduler().setup()
            jobs = [job for job in schedule.get_jobs() if job.job_func.func.__name__ == "_refresh_locations"]
        finally:
            schedule.clear()

        assert len(jobs) == 1
        assert str(jobs[0].at_time) == "01:40:00"
