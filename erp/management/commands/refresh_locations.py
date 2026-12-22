from django.core.management.base import BaseCommand, CommandError

from erp.provider import locations


class Command(BaseCommand):
    help = "Load the communes and départements of geo.api.gouv.fr into the cache, for the location search"

    def handle(self, *args, **options):
        try:
            nb_communes, nb_departements = locations.refresh()
        except Exception as err:
            raise CommandError(f"Chargement impossible, les données en cache sont inchangées : {err}") from err

        self.stdout.write(
            self.style.SUCCESS(f"{nb_communes} communes et {nb_departements} départements chargés dans Redis")
        )
