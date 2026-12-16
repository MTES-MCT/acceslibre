import re

from django.conf import settings
from django.contrib.gis.geos import Polygon
from django.urls import reverse
from django.utils.translation import gettext as translate

from erp.models import Erp
from erp.provider.search import filter_erp_by_location, filter_erps_by_equipments


def cleaned_search_params_as_dict(get_parameters):
    allow_list = ("where", "what", "lat", "lon", "code", "search_type", "postcode", "street_name", "municipality")
    cleaned_dict = {
        k: "" if get_parameters.get(k, "") == "None" else get_parameters.get(k, "")
        for k, _ in get_parameters.items()
        if k in allow_list
    }
    cleaned_dict["where"] = cleaned_dict.get("where") or translate("France entière")
    return cleaned_dict


def _is_distance_search(search_type):
    return search_type in (
        settings.ADRESSE_DATA_GOUV_SEARCH_TYPE_HOUSENUMBER,
        "Autour de moi",
        translate("Autour de moi"),
    )


def build_queryset(filters, request_get, with_zone=False):
    base_queryset = Erp.objects.published().with_activity().with_commune()
    if "where" in filters:
        filters["city"], filters["code_departement"] = clean_address(filters.get("where"))

    queryset = filter_erp_by_location(base_queryset, **filters)
    queryset = filter_erps_by_equipments(queryset, request_get.getlist("equipments", []))
    if with_zone and "zone" in request_get:
        min_lng, min_lat, max_lng, max_lat = map(float, request_get["zone"].split(","))
        bbox_polygon = Polygon.from_bbox((min_lng, min_lat, max_lng, max_lat))
        queryset = queryset.filter(geom__within=bbox_polygon)

    if filters.get("what"):
        queryset = queryset.search_what(filters["what"])
        if _is_distance_search(filters.get("search_type")):
            queryset = queryset.order_by("distance")

    return queryset


def clean_address(where):
    """
    where is a string as returned by geoloc API on frontend side. It returns city and code_departement, this is pure string
    work, nothing coming from a database or elsewhere.
    For ex:
        "Paris (75006)" returns ("Paris", "75")
        "Lille (59)" returns ("Lille", "59")
        "Strasbourg" returns ("Strasbourg", "")
        "10 Rue Marin 69160 Tassin-la-Demi-Lune" returns ("Tassin-la-Demi-Lune", "")
    """
    where = (where or "()").strip()

    # remove code departement in where
    address = re.split(r"\(|\)", where)
    city = where
    code_departement = ""
    if len(address) >= 2:
        city = address[0].strip()
        code_departement = address[1]
    elif found := re.search(r".* [0-9]{5} (.*)", where):
        city = found.groups(1)[0]
    return city, code_departement


def get_contrib_steps_with_url(erp_slug: str):
    return [
        (
            {
                "url": reverse("contrib_edit_infos", kwargs={"erp_slug": erp_slug}),
                "step_name": translate("Informations"),
                "step": 1,
            }
        ),
        (
            {
                "url": reverse("contrib_a_propos", kwargs={"erp_slug": erp_slug}),
                "step_name": translate("À propos"),
                "step": 2,
            }
        ),
        (
            {
                "url": reverse("contrib_transport", kwargs={"erp_slug": erp_slug}),
                "step_name": translate("Transport et stationnement"),
                "step": 3,
            }
        ),
        (
            {
                "url": reverse("contrib_exterieur", kwargs={"erp_slug": erp_slug}),
                "step_name": translate("Chemin extérieur vers l’entrée"),
                "step": 4,
            }
        ),
        (
            {
                "url": reverse("contrib_entree", kwargs={"erp_slug": erp_slug}),
                "step_name": translate("L’entrée"),
                "step": 5,
            }
        ),
        (
            {
                "url": reverse("contrib_accueil", kwargs={"erp_slug": erp_slug}),
                "step_name": translate("Accueil et prestations"),
                "step": 6,
            }
        ),
        (
            {
                "url": reverse("contrib_commentaire", kwargs={"erp_slug": erp_slug}),
                "step_name": translate("Informations complémentaires"),
                "step": 7,
            }
        ),
    ]
