from django.db import migrations, models


CHOICES = [
    ("acceslibre", "Base de données Acceslibre"),
    ("acceo", "Acceo"),
    ("admin", "Back-office"),
    ("api", "API"),
    ("entreprise_api", "API Entreprise (publique)"),
    ("cconforme", "cconforme"),
    ("gendarmerie", "Gendarmerie"),
    ("lorient", "Lorient"),
    ("nestenn", "Nestenn"),
    ("opendatasoft", "API OpenDataSoft"),
    ("public", "Saisie manuelle publique"),
    ("public_erp", "API des établissements publics"),
    ("sap", "Sortir À Paris"),
    ("service_public", "Service Public"),
    ("sirene", "API Sirene INSEE"),
    ("tourisme-handicap", "Tourisme & Handicap"),
    ("typeform", "Questionnaires Typeform"),
    ("typeform_musee", "Questionnaires Typeform Musée"),
    ("centres-vaccination", "Centres de vaccination"),
    ("dell", "Dell"),
    ("outscraper", "Outscraper"),
    ("scrapfly", "Scrapfly"),
    ("scrapfly2", "Scrapfly2"),
    ("tally", "Tally"),
    ("laposte", "La Poste"),
    ("rnb", "Référentiel National des Bâtiments"),
    ("auto-ecole", "Auto-école"),
    ("doctolib", "Doctolib"),
    ("annuaire-sante", "Annuaire Santé"),
    ("panoramax", "Panoramax"),
    ("apidae", "Apidae"),
    ("data_es", "Data équipements sportifs"),
    ("ed_nat", "Éducation nationale"),
]


class Migration(migrations.Migration):
    dependencies = [
        ("erp", "0199_accueil_ascenseur_etage_choices"),
    ]

    operations = [
        migrations.AlterField(
            model_name="erp",
            name="source",
            field=models.CharField(
                choices=CHOICES,
                default="public",
                help_text="Nom de la source de données dont est issu cet ERP",
                max_length=100,
                null=True,
                verbose_name="Source",
            ),
        ),
        migrations.AlterField(
            model_name="externalsource",
            name="source",
            field=models.CharField(
                choices=CHOICES,
                default="public",
                help_text="Nom de la source de données dont est issu cet ERP",
                max_length=100,
                null=True,
                verbose_name="Source",
            ),
        ),
    ]
