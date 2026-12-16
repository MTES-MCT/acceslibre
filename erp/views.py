import base64
import datetime
import json
import urllib
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from uuid import UUID

import pydyf
import qrcode
import reversion
from django.conf import settings
from django.contrib import admin, messages
from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.auth.decorators import login_required
from django.contrib.contenttypes.models import ContentType
from django.contrib.staticfiles import finders
from django.contrib.staticfiles.storage import staticfiles_storage
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import HttpResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import translation
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.safestring import mark_safe
from django.utils.translation import get_language
from django.utils.translation import gettext as translate
from django.views.generic import TemplateView
from django_ratelimit.decorators import ratelimit
from reversion.views import create_revision
from weasyprint import HTML
from weasyprint.urls import URLFetcher

from api.views import WidgetSerializer
from core.lib import geo, url
from core.mailer import BrevoMailer
from core.paginator import CachedCountPaginator
from core.utils import real_ip_key
from erp import forms, schema, serializers
from erp.export.tasks import generate_csv_file
from erp.forms import CombinedAccessibiliteForm, get_contrib_forms_for_activity
from erp.models import (
    ACTIVITY_GROUPS,
    Activite,
    ActivitiesGroup,
    ActivitySuggestion,
    Commune,
    Departement,
    Erp,
    ErpTransferRequest,
    ExternalSource,
)
from erp.provider import acceslibre
from erp.provider import panoramax as panoramax_provider
from erp.provider import search as provider_search
from erp.provider.search import get_equipments, get_equipments_shortcuts
from erp.transfer_requests import (
    perform_transfer,
    refuse_transfer,
    send_transfer_request_to_old_owner,
)
from erp.utils import build_queryset, clean_address, cleaned_search_params_as_dict, get_contrib_steps_with_url
from stats import queries
from stats.models import Challenge, ChallengePlayer
from subscription.models import ErpSubscription

HOURS = 60 * 60


def handler403(request, exception):
    return render(
        request,
        "403.html",
        context={"exception": exception},
        status=403,
    )


def handler404(request, exception):
    return render(
        request,
        "404.html",
        context={"exception": exception},
        status=404,
    )


def handler500(request):
    return render(request, "500.html", context={}, status=500)


def make_geojson(erp_qs):
    """Returns a geojson mapping, to be rendered in templates through the `json_script` filter.

    A mapping is returned rather than a serialized string: `json_script` is the only rendering
    path that escapes `<`, `>` and `&`, without which an establishment name could break out of
    the surrounding `<script>` block.
    """
    return json.loads(
        serializers.SpecialErpSerializer().serialize(
            erp_qs,
            geometry_field="geom",
            use_natural_foreign_keys=True,
            fields=[
                "uuid",
                "nom",
                "activite__nom",
                "activite__vector_icon",
                "adresse",
                "absolute_url",
            ],
        )
    )


def home(request):
    return render(
        request,
        "index.html",
        context={
            "erps_count": queries.get_total_published_erps(),
            "partners": schema.PARTENAIRES,
            "page_type": "home",
        },
    )


def about_us(request):
    return render(
        request,
        "editorial/qui-sommes-nous.html",
        context={
            "page_type": "about-us",
            "total_active_contributors": queries.get_active_contributors_count(),
        },
    )


def challenges(request):
    today = datetime.datetime.today()
    challenges = Challenge.objects.filter(active=True)
    panoramax_photos_count = ExternalSource.objects.filter(source=ExternalSource.SOURCE_PANORAMAX).count()

    return render(
        request,
        "challenge/list.html",
        context={
            "today": today,
            "challenges": challenges,
            "panoramax_photos_count": panoramax_photos_count,
            "challenges_en_cours": challenges.filter(start_date__lte=today, end_date__gt=today),
            "challenges_termines": challenges.filter(end_date__lt=today).order_by("-end_date"),
            "challenges_a_venir": challenges.filter(
                start_date__gt=today,
            ),
            "page_type": "challenges",
        },
    )


@login_required
def challenge_inscription(request, challenge_slug=None):
    challenge = get_object_or_404(Challenge, slug=challenge_slug)
    today = datetime.datetime.today()
    challenges = Challenge.objects.filter(
        Q(active=True)
        & (
            Q(
                start_date__gt=today,
            )
            | Q(start_date__lte=today, end_date__gt=today)
        )
    )
    if request.user.email in challenges.values_list("players__email", flat=True):
        messages.add_message(request, messages.ERROR, translate("Vous participez déjà à un autre challenge."))
    elif request.user not in challenge.players.all():
        challenge.players.add(request.user)
        messages.add_message(request, messages.SUCCESS, translate("Votre inscription a bien été enregistrée."))
    else:
        messages.add_message(request, messages.INFO, translate("Vous êtes déjà inscrit au challenge."))
    return redirect("challenges")


@login_required
def challenge_unsubscription(request, challenge_slug):
    challenge = get_object_or_404(Challenge, slug=challenge_slug)

    if request.user not in challenge.players.all():
        messages.add_message(request, messages.ERROR, translate("Votre inscription à ce challenge n'a pas été trouvée"))

    ChallengePlayer.objects.filter(player=request.user, challenge=challenge).delete()
    messages.add_message(request, messages.SUCCESS, translate("Vous n'êtes plus inscrit à ce challenge."))

    return redirect("mes_challenges")


def challenge_ddt(request):
    today = datetime.datetime.today()
    challenge = Challenge.objects.get(slug="challenge-ddt")
    return render(
        request,
        "challenge/podium.html",
        context={
            "start_date": challenge.start_date,
            "stop_date": challenge.end_date,
            "today": today,
            "top_contribs": challenge.get_classement(),
            "total_contributions": challenge.nb_erp_total_added,
        },
    )


def challenge_detail(request, challenge_slug=None):
    challenge = get_object_or_404(Challenge, slug=challenge_slug)
    today = datetime.datetime.today()
    return render(
        request,
        f"challenge/detail_{challenge.version}.html",
        context={
            "challenge": challenge,
            "start_date": challenge.start_date,
            "stop_date": challenge.end_date,
            "today": today,
            "top_contribs": challenge.get_classement(),
            "total_participants": challenge.players.count(),
            "total_contributions": challenge.nb_erp_total_added,
            "page_type": "challenge",
        },
    )


def communes(request):
    communes_qs = Commune.objects.erp_stats().only("nom", "slug", "departement", "geom")[:12]
    latest = Erp.objects.select_related("activite", "commune_ext").published().order_by("-id")[:17]
    return render(
        request,
        "communes.html",
        context={"communes": communes_qs, "latest": latest},
    )


def _search_commune_code_postal(qs, code_insee):
    commune = None
    if code_insee:
        commune = Commune.objects.filter(code_insee=code_insee).first()
    return (
        commune,
        qs.in_code_postal(commune) if commune else qs,
    )


def _search_page_rate(group, request):
    return settings.FRONT_SEARCH_PAGE_RATE


@ratelimit(key=real_ip_key, rate=_search_page_rate, method="GET", block=False)
def search(request):
    if getattr(request, "limited", False):
        return HttpResponse(translate("Trop de requêtes, merci de réessayer dans un instant."), status=429)

    filters = cleaned_search_params_as_dict(request.GET)
    queryset = build_queryset(filters, request.GET)
    zoom_level = settings.MAP_DEFAULT_ZOOM
    search_type = filters.get("search_type")
    where_keyword = filters.get("municipality") or filters.get("code")
    department_json = None
    if request.GET.get("municipality"):
        municipality = Commune.objects.filter(nom=request.GET["municipality"]).first()
        if municipality:
            zoom_level = municipality.get_zoom()
    elif search_type in (
        settings.ADRESSE_DATA_GOUV_SEARCH_TYPE_STREET,
        settings.ADRESSE_DATA_GOUV_SEARCH_TYPE_CITY,
    ):
        zoom_level = settings.MAP_DEFAULT_ZOOM_STREET
    elif search_type == settings.IN_DEPARTMENT_SEARCH_TYPE:
        zoom_level = settings.MAP_DEFAULT_ZOOM_STREET
        department = Departement.objects.filter(code=filters.get("code")).first()
        department_json = geo.lonlat_to_latlon(department.contour.coords) if department and department.contour else None
    elif search_type == settings.ADRESSE_DATA_GOUV_SEARCH_TYPE_HOUSENUMBER:
        zoom_level = settings.MAP_DEFAULT_ZOOM_HOUSENUMBER

    cache_key = CachedCountPaginator.get_cache_key(request)
    paginator = CachedCountPaginator(
        queryset,
        per_page=50,
        cache_key=cache_key,
        cache_timeout=120,
    )
    pager = paginator.get_page(request.GET.get("page") or 1)
    pager_base_url = url.encode_qs(**filters)

    context = {
        **filters,
        "pager": pager,
        "pager_base_url": pager_base_url,
        "paginator": paginator,
        "dynamic_map": True,
        "equipments_shortcuts": get_equipments_shortcuts(),
        "equipments": get_equipments(),
        "zoom_level": zoom_level,
        "geojson_list": make_geojson(pager),
        "search_type": search_type,
        "where_keyword": where_keyword,
        "departement_json": department_json,
        "should_refresh_map_on_load": search_type != settings.IN_DEPARTMENT_SEARCH_TYPE,
        "page_type": "erps-search",
        "display_filters": True,
        "map_options": {
            "zoomControl": False,
            "zoomPosition": "topright",
        },
    }
    return render(request, "search/results.html", context=context)


@login_required
def export(request):
    query_params = request.GET.urlencode()
    filters = cleaned_search_params_as_dict(request.GET)
    queryset = build_queryset(filters, request.GET, with_zone=True)
    if queryset.count() > 40000:
        message = mark_safe(
            translate(
                "Nous ne pouvons exporter la liste. L’export est limité à 40 000 établissements maximum. "
                "Un export complet de nos données est téléchargeable "
                '<a href="https://www.data.gouv.fr/fr/datasets/accessibilite-des-etablissements-recevant-du-public-erp-pour-les-personnes-en-situation-de-handicap/">ici</a>.'
            )
        )

        return JsonResponse({"success": False, "message": message}, status=400)

    generate_csv_file.delay(query_params, request.user.email, request.user.username)

    message = translate("L'export a été lancé avec succès. Vous recevrez un email avec un lien vers le fichier CSV.")
    return JsonResponse({"success": True, "message": message}, status=200)


@login_required
def panoramax_add(request, erp_slug):
    erp = get_object_or_404(Erp, slug=erp_slug)
    if not erp.can_be_modified_by(request.user):
        return HttpResponseForbidden()

    if request.method == "POST":
        image_id = request.POST.get("image_id")
        xyz_raw = request.POST.get("xyz")

        if erp.sources.filter(source=ExternalSource.SOURCE_PANORAMAX).exists():
            erp.sources.filter(source=ExternalSource.SOURCE_PANORAMAX).delete()
        erp.sources.create(source=ExternalSource.SOURCE_PANORAMAX, source_id=f"{image_id}|{xyz_raw}")
        messages.add_message(request, messages.SUCCESS, translate("L'image Panoramax a bien été ajoutée."))
        return redirect(erp.get_absolute_url())

    image_id = panoramax_provider.get_image_id(erp.geom.y, erp.geom.x)
    if not image_id:
        messages.add_message(
            request, messages.WARNING, translate("La zone géographique de l'établissement n'est pas couverte.")
        )
        return redirect(erp.get_absolute_url())
    return render(request, "erp/panoramax_add.html", context={"erp": erp, "image_id": image_id})


@login_required
def panoramax(request):
    if request.method == "POST":
        image_id = request.POST.get("image_id")
        xyz_raw = request.POST.get("xyz")
        erp_id = request.POST.get("erp_id")

        erp = get_object_or_404(Erp, pk=erp_id)
        erp.sources.create(source=ExternalSource.SOURCE_PANORAMAX, source_id=f"{image_id}|{xyz_raw}")
        return redirect(reverse("panoramax"))

    def _find_erp_to_match():
        erp = (
            Erp.objects.published()
            .filter(commune__unaccent__in=settings.PANORAMAX_OPENED_CITIES)
            .exclude(sources__source="panoramax")
            .order_by("?")
            .first()
        )
        image_id = panoramax_provider.get_image_id(erp.geom.y, erp.geom.x)
        if image_id:
            return (erp, image_id)
        return _find_erp_to_match()

    erp, image_id = _find_erp_to_match()
    return render(request, "panoramax.html", context={"erp": erp, "image_id": image_id})


def search_in_municipality(request, commune_slug):
    municipality = get_object_or_404(Commune, slug=commune_slug)
    filters = cleaned_search_params_as_dict(request.GET)
    base_queryset = Erp.objects.published().with_activity().with_commune()
    postal_code_prefix = municipality.departement.replace("2A", "20").replace("2B", "20")
    queryset = base_queryset.filter(commune=municipality.nom, code_postal__startswith=postal_code_prefix)
    queryset = queryset.search_what(filters.get("what"))
    paginator = Paginator(queryset, 10)
    pager = paginator.get_page(request.GET.get("page") or 1)

    context = {
        **filters,
        "pager": pager,
        "pager_base_url": url.encode_qs(**filters),
        "paginator": paginator,
        "where": str(municipality),
        "commune": municipality,
        "commune_json": municipality.to_map_data(),
        "display_filters": False,
        "geojson_list": make_geojson(pager),
        "search_type": settings.ADRESSE_DATA_GOUV_SEARCH_TYPE_CITY,
        "municipality": municipality.nom,
        "page_type": "erps-search",
        "map_options": {
            "zoomControl": False,
            "zoomPosition": "topright",
        },
    }
    return render(request, "search/results.html", context=context)


class EditorialView(TemplateView):
    template_name = "editorial/base.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        return context


@admin.site.admin_view  # staff only, with a verified 2FA session
def erp_remove_source_panoramax(request, erp_slug):
    erp = get_object_or_404(Erp, slug=erp_slug)
    # A GET comes from the redirect following a 2FA login: go back to the ERP, the user has to confirm the removal there.
    if request.method == "POST":
        erp.sources.filter(source=ExternalSource.SOURCE_PANORAMAX).delete()
        messages.add_message(request, messages.SUCCESS, translate("L'image Panoramax a bien été supprimée."))
    return redirect(reverse("commune_erp", kwargs={"erp_slug": erp_slug, "commune": erp.commune}))


def erp_details(request, commune, erp_slug, activite_slug=None):
    referer = "/"
    if url_has_allowed_host_and_scheme(request.META.get("HTTP_REFERER") or "", allowed_hosts=settings.ALLOWED_HOSTS):
        referer = request.META.get("HTTP_REFERER") or "/"

    base_qs = (
        Erp.objects.select_related(
            "accessibilite",
            "activite",
            "user",
            "commune_ext",
        )
        .prefetch_related(
            "sources",
        )
        .published()
        .filter(slug=erp_slug)
    )

    erp = get_object_or_404(base_qs)

    need_redirect = False
    if erp.commune_ext and not (commune in erp.commune_ext.slug or erp.commune_ext.slug in commune):
        # NOTE: the last 2 conditions are here to manage "arrondissements" in commune ext
        need_redirect = True

    if activite_slug and (erp.activite.slug != activite_slug):
        need_redirect = True

    # NOTE: ATM we won't have this case as we fetch the erp from its slug. But the aim is to fetch it by its id/uuid
    if erp_slug != erp.slug:
        need_redirect = True

    if need_redirect:
        return redirect(erp.get_absolute_url())

    need_translation = False
    current_language = get_language()
    if current_language != "fr":
        need_translation = True

    user_is_subscribed = request.user.is_authenticated and erp.is_subscribed_by(request.user)

    has_th = bool(schema.LABEL_TH in (erp.accessibilite.labels or []))
    th_labels = []
    if has_th:
        th_labels = [
            value for key, value in schema.HANDICAP_CHOICES if key in (erp.accessibilite.labels_familles_handicap or [])
        ]

    erp_image_id = None
    erp_xyz = None
    if erp.sources.filter(source=ExternalSource.SOURCE_PANORAMAX).exists():
        erp_image = erp.sources.filter(source=ExternalSource.SOURCE_PANORAMAX).first().source_id
        if erp_image:
            erp_image_id, erp_xyz = erp_image.split("|")

    groups = erp.activite.groups.all() if erp.activite else []
    should_display_education_accessibility_details = ACTIVITY_GROUPS["SCHOOL"] in [g.name for g in groups]

    # Large establishments accessibility details can also be in ERP that aren't related to ed nat
    should_display_large_establishments_accessibility_details = any(
        g.name in (ACTIVITY_GROUPS["LARGE_ESTABLISHMENTS"], ACTIVITY_GROUPS["SCHOOL"]) for g in groups
    )
    absolute_uri = erp.get_absolute_uri()

    timestamps = erp.get_global_timestamps()

    versions = erp.get_versions()
    history = erp.get_history()

    can_have_image = erp.commune in settings.PANORAMAX_OPENED_CITIES

    return render(
        request,
        "erp/index.html",
        context={
            "activite": erp.activite,
            "commune": erp.commune_ext,
            "commune_json": erp.commune_ext.to_map_data() if erp.commune_ext else None,
            "erp": erp,
            "geojson_list": make_geojson([erp]),
            "access": erp.accessibilite,
            "widget_tag": erp.widget_code,
            "url_widget_js": f"{settings.SITE_ROOT_URL}/static/js/widget.js",
            "root_url": settings.SITE_ROOT_URL,
            "user_is_subscribed": user_is_subscribed,
            "th_labels": th_labels,
            "should_display_education_accessibility_details": should_display_education_accessibility_details,
            "should_display_large_establishments_accessibility_details": should_display_large_establishments_accessibility_details,
            "social_links": {
                "x": f"https://x.com/intent/post?text={absolute_uri}",
                "linkedin": f"https://www.linkedin.com/shareArticle?url={absolute_uri}",
                "facebook": f"https://www.facebook.com/sharer.php?u={absolute_uri}",
            },
            "erp_absolute_uri": absolute_uri,
            "map_options": {
                "scrollWheelZoom": False,
                "dragging": False,
                "zoomControl": False,
                "gestureHandling": True,
            },
            "previous_url": referer,
            "image_id": erp_image_id,
            "xyz": erp_xyz,
            "versions": versions,
            "timestamps": timestamps,
            "history": history,
            "erp_can_have_image": can_have_image,
            "erp_can_be_modified": erp.can_be_modified_by(request.user),
            "need_translation": need_translation,
        },
    )


def from_uuid(request, uuid):
    erp = get_object_or_404(Erp.objects.published(), uuid=uuid)
    return redirect(erp.get_absolute_url())


def widget_from_uuid(request, uuid):
    # The widget is fetched cross-origin, so the language cookie is never sent: let the host site
    # force the language through `?lang=`, otherwise fall back on the visitor's Accept-Language.
    lang = request.GET.get("lang")
    if lang not in dict(settings.LANGUAGES):
        return _widget_from_uuid(request, uuid)

    with translation.override(lang):
        response = _widget_from_uuid(request, uuid)
    response.headers["Content-Language"] = lang
    return response


def _widget_from_uuid(request, uuid):
    def _render_404():
        return render(
            request, "erp/widget/404.html", context={"ref_uuid": uuid, "base_url": f"{settings.SITE_ROOT_URL}"}
        )

    try:
        UUID(uuid)
    except ValueError:
        return _render_404()

    # activite, commune_ext is used in template when get_absolute_uri
    erp = Erp.objects.select_related("accessibilite", "activite", "commune_ext").published().filter(uuid=uuid).first()

    if not erp:
        return _render_404()

    access_sections = WidgetSerializer(erp).data["sections"]
    access_data = {}
    for entry in access_sections:
        separator = (
            ", "
            if entry["title"] in [translate("équipements sourd et malentendant"), translate("audiodescription")]
            else " \n "
        )
        access_data[entry["title"]] = {"label": separator.join(entry["labels"]), "icon": entry["icon"]}

    return render(
        request,
        "erp/widget/index.html",
        context={
            "ref_uuid": erp.uuid,
            "accessibilite_data": access_data,
            "erp": erp,
            "base_url": f"{settings.SITE_ROOT_URL}",
        },
    )


@login_required
def confirm_up_to_date(request, erp_slug):
    erp = get_object_or_404(Erp, slug=erp_slug, published=True)
    if not request.method == "POST":
        return redirect(erp.get_absolute_url())

    if not erp.can_be_modified_by(request.user):
        messages.add_message(
            request,
            messages.ERROR,
            translate("Cette fiche vaut RPA et ne peut pas être mise à jour, veuillez contacter le support."),
        )
        return redirect(erp.get_absolute_url())

    erp.confirm_up_to_date(request.user)
    messages.add_message(request, messages.SUCCESS, translate("Merci de votre contribution."))
    return redirect(erp.get_absolute_url())


@login_required
def claim(request, erp_slug):
    erp = get_object_or_404(Erp, slug=erp_slug)

    if not request.method == "POST":
        return redirect(erp.get_absolute_url())

    if not erp.can_be_modified_by(request.user):
        messages.add_message(
            request,
            messages.ERROR,
            translate("Cette fiche vaut RPA et ne peut pas être revendiquée, veuillez contacter le support."),
        )
        return redirect(erp.get_absolute_url())

    if request.user == erp.user:
        messages.add_message(
            request,
            messages.WARNING,
            translate("Vous êtes déjà le gestionnaire de cette fiche."),
        )
        return redirect(erp.get_absolute_url())

    with reversion.create_revision():
        erp.user = request.user
        erp.user_type = Erp.USER_ROLE_GESTIONNAIRE
        erp.save()
        reversion.set_comment(f"Fiche attribuée à {request.user.username}")
        reversion.set_user(request.user)

    ErpSubscription.subscribe(erp, erp.user)

    LogEntry.objects.create(
        user=request.user,
        content_type=ContentType.objects.get_for_model(Erp),
        object_id=erp.id,
        object_repr=erp.nom,
        action_flag=CHANGE,
        change_message=f"{request.user.email} s'est déclaré gestionnaire sur {erp.nom}",
    )

    return render(request, "erp/claimed.html", context={"erp": erp, "page_type": "claim"})


@login_required
def transfer_erp(request, erp_slug):
    erp = get_object_or_404(Erp, slug=erp_slug)

    if not request.method == "POST":
        return redirect(erp.get_absolute_url())

    if not erp.rpa:
        messages.add_message(
            request,
            messages.ERROR,
            translate(
                "Seules les fiches conformes au registre public d'accessibilité peuvent changer de gestionnaire."
            ),
        )
        return redirect(erp.get_absolute_url())

    if erp.user is None:
        messages.add_message(
            request,
            messages.ERROR,
            translate("Cette fiche n'a pas de gestionnaire actuel, veuillez contacter le support."),
        )
        return redirect(erp.get_absolute_url())

    if request.user == erp.user:
        messages.add_message(
            request,
            messages.WARNING,
            translate("Vous êtes déjà le gestionnaire de cette fiche."),
        )
        return redirect(erp.get_absolute_url())

    if ErpTransferRequest.objects.filter(erp=erp, status=ErpTransferRequest.STATUS_PENDING).exists():
        messages.add_message(
            request,
            messages.WARNING,
            translate("Une demande de changement de gestionnaire est déjà en cours pour cette fiche."),
        )
        return redirect(erp.get_absolute_url())

    try:
        with transaction.atomic():
            transfer_request = ErpTransferRequest.objects.create(
                erp=erp,
                previous_manager=erp.user,
                new_manager=request.user,
            )
    except IntegrityError:
        if not ErpTransferRequest.objects.filter(erp=erp, status=ErpTransferRequest.STATUS_PENDING).exists():
            raise
        messages.add_message(
            request,
            messages.WARNING,
            translate("Une demande de changement de gestionnaire est déjà en cours pour cette fiche."),
        )
        return redirect(erp.get_absolute_url())

    if not send_transfer_request_to_old_owner(transfer_request):
        transfer_request.delete()
        messages.add_message(
            request,
            messages.ERROR,
            translate("L'email n'a pas pu être envoyé au gestionnaire actuel, veuillez réessayer."),
        )
        return redirect(erp.get_absolute_url())

    return render(
        request,
        "erp/transfer_requested.html",
        context={"erp": erp, "transfer_request": transfer_request, "page_type": "claim"},
    )


def transfer_erp_response(request, token):
    transfer_request = get_object_or_404(ErpTransferRequest, token=token)
    erp = transfer_request.erp

    action = request.POST.get("action")

    if request.method == "POST" and action in ("accept", "refuse"):
        already_processed = transfer_request.status != ErpTransferRequest.STATUS_PENDING
        if not already_processed:
            if action == "accept":
                perform_transfer(transfer_request)
            else:
                refuse_transfer(transfer_request)
        return render(
            request,
            "erp/transfer_response.html",
            context={
                "erp": erp,
                "transfer_request": transfer_request,
                "transfer_done": True,
                "accepted": transfer_request.status == ErpTransferRequest.STATUS_ACCEPTED,
                "already_processed": already_processed,
                "page_type": "claim",
            },
        )

    return render(
        request,
        "erp/transfer_response.html",
        context={
            "erp": erp,
            "transfer_request": transfer_request,
            "transfer_done": False,
            "already_processed": transfer_request.status != ErpTransferRequest.STATUS_PENDING,
            "page_type": "claim",
        },
    )


@login_required
@create_revision(request_creates_revision=lambda x: True)
def contrib_delete(request, erp_slug):
    erp = get_object_or_404(Erp, slug=erp_slug, user=request.user)
    if request.method == "POST":
        form = forms.PublicErpDeleteForm(request.POST)
        if form.is_valid():
            erp.delete()
            messages.add_message(request, messages.SUCCESS, translate("L'établissement a été supprimé."))
            return redirect("mes_erps")
    else:
        form = forms.PublicErpDeleteForm()
    return render(
        request,
        template_name="contrib/delete.html",
        context={"erp": erp, "form": form},
    )


@login_required
def contrib_start(request):
    form = forms.ProviderGlobalSearchForm(request.GET or None)

    if form.is_valid():
        return redirect(f"{reverse('contrib_global_search')}?{urllib.parse.urlencode(form.cleaned_data)}")

    return render(
        request,
        template_name="contrib/0-start.html",
        context={"form": form, "step": 0, "page_type": "contrib-form"},
    )


@login_required
def contrib_global_search(request):
    results = error = activite = None
    commune = city = ""
    results = []
    pagination_size = 6

    form = forms.ProviderGlobalSearchForm(request.GET, initial=request.GET.copy())
    if form.is_valid():
        need_external_api_search = True
        if request.GET.get("search_type") in ("housenumber", "street"):
            # Business rule: we do not want to search in external API if the user is providing a full address. We are
            # assuming he knows what he is doing and does not need help with some external API results.
            need_external_api_search = False

        if request.GET.get("activity_slug"):
            activite = Activite.objects.filter(slug=request.GET.get("activity_slug")).first()

        query_terms_for_api = (what_lower := request.GET.get("what", "").lower()) or (
            activite.nom if activite else None
        )

        if query_terms_for_api and need_external_api_search:
            try:
                if need_external_api_search:
                    results = provider_search.global_search(
                        query_terms_for_api,
                        request.GET.get("code"),
                        activity=activite,
                    )
            except RuntimeError as err:
                error = err

        qs_results_bdd = Erp.objects.select_related("accessibilite", "activite", "commune_ext").published()

        if activite:
            qs_results_bdd = qs_results_bdd.filter(activite=activite)

        commune, qs_results_bdd = _search_commune_code_postal(qs_results_bdd, request.GET.get("code"))

        if what_lower:
            qs_results_bdd = qs_results_bdd.search_what(what_lower)

        qs_results_bdd = qs_results_bdd[:pagination_size]
        results = acceslibre.parse_etablissements(qs_results_bdd, results)

        city, _ = clean_address(request.GET.get("where"))

    return render(
        request,
        template_name="contrib/0a-search_results.html",
        context={
            "form": form,
            "commune_search": commune,
            "step": 1,
            "next_step_title": schema.SECTION_TRANSPORT,
            "results": results[:pagination_size],
            "error": error,
            "query": {
                "nom": request.GET.get("what"),
                "commune": city,
                "lat": request.GET.get("lat"),
                "lon": request.GET.get("lon"),
                "activite": activite.pk if activite else None,
                "activite_slug": activite.slug if activite else None,
                "new_activity": request.GET.get("new_activity"),
                "code_postal": request.GET.get("postcode"),
            },
            "page_type": "contrib-form",
        },
    )


@login_required
@create_revision(request_creates_revision=lambda x: True)
def contrib_admin_infos(request):
    data = erp = external_erp = None
    data_error = None
    existing_matches = None
    duplicated = False
    suggested_activity = None

    if request.method == "POST":
        form = forms.PublicErpAdminInfosForm(request.POST, ignore_duplicate_check=request.POST.get("force") == "1")
        if form.is_valid():
            existing_matches = Erp.objects.find_existing_matches(
                form.cleaned_data.get("nom"), form.cleaned_data.get("geom")
            ).with_activity()

            suggested_activity = form.data.get("nouvelle_activite")

            if suggested_activity:
                widget = form.fields["nouvelle_activite"].widget
                widget.attrs["class"] = " ".join(
                    [cls for cls in widget.attrs.get("class", "").split() if cls != "hidden"]
                )

            if not existing_matches or request.POST.get("force") == "1":
                erp = form.save(commit=False)
                erp.published = False
                activite = form.cleaned_data.get("activite")
                erp.activite = activite
                erp.save(editor=request.user)
                if erp.has_miscellaneous_activity:
                    ActivitySuggestion.objects.create(
                        name=form.cleaned_data.get("nouvelle_activite"), erp=erp, user=request.user
                    )
                messages.add_message(request, messages.SUCCESS, translate("Les données ont été enregistrées."))
                return redirect("contrib_a_propos", erp_slug=erp.slug)
        else:
            error_message = (form.errors.get("__all__", [""])[0] or "").lower()
            duplicated = bool("existe déjà" in error_message or translate("existe déjà") in error_message)
    else:
        encoded_data = request.GET.get("data")
        try:
            data = serializers.decode_provider_data(encoded_data)
        except RuntimeError as err:
            data_error = err
        else:
            data_erp = data.copy()
            try:
                if "activite_slug" in data:
                    data_erp["activite"] = data["activite"] = Activite.objects.get(slug=data["activite_slug"])
            except Activite.DoesNotExist:
                pass

            data["nouvelle_activite"] = data_erp.pop("new_activity", "")
            data_erp.pop("activite_slug", None)
            data_erp.pop("coordonnees", None)
            data_erp.pop("naf", None)
            data_erp.pop("lat", None)
            data_erp.pop("lon", None)
            external_erp = Erp(**data_erp)
        form = forms.PublicErpAdminInfosForm(initial=data)

        if data["nouvelle_activite"]:
            widget = form.fields["nouvelle_activite"].widget
            widget.attrs["class"] = " ".join([cls for cls in widget.attrs.get("class", "").split() if cls != "hidden"])
            suggested_activity = data["nouvelle_activite"]

    return render(
        request,
        template_name="contrib/1-admin-infos.html",
        context={
            "step": 1,
            "next_step_title": schema.SECTION_A_PROPOS,
            "contrib_steps_with_url": get_contrib_steps_with_url(erp.slug) if erp and hasattr(erp, "slug") else None,
            "current_step_url": reverse("contrib_admin_infos", kwargs={"erp_slug": erp.slug})
            if erp and hasattr(erp, "slug")
            else None,
            "form": form,
            "data_error": data_error,
            "existing_matches": existing_matches,
            "erp": erp,
            "external_erp": external_erp,
            "suggested_activity": suggested_activity,
            "other_activity": Activite.objects.only("id").get(slug=Activite.SLUG_MISCELLANEOUS),
            "duplicated": duplicated,
            "map_options": {
                # Makes sure the movements on the map are made on purpose
                "gestureHandling": True,
            },
            "page_type": "contrib-form",
        },
    )


@login_required
@create_revision(request_creates_revision=lambda x: True)
def contrib_edit_infos(request, erp_slug):
    erp = get_object_or_404(Erp, slug=erp_slug)
    if not erp.can_be_modified_by(request.user):
        return HttpResponseForbidden()

    initial = {"lat": Decimal(erp.geom.y), "lon": Decimal(erp.geom.x)}
    is_erp_owner = erp.user_id == request.user.id
    is_from_import_and_has_no_user = erp.user_id is None and erp.user_type == "system"

    if is_erp_owner or is_from_import_and_has_no_user:
        libelle_next = schema.SECTION_A_PROPOS
        next_route = "contrib_a_propos"
    else:
        libelle_next = schema.SECTION_TRANSPORT
        next_route = schema.SECTIONS[schema.SECTION_TRANSPORT]["edit_route"]

    if request.method == "POST":
        form = forms.PublicErpEditInfosForm(request.POST, instance=erp, initial=initial)
        if form.is_valid():
            if not form.has_changed():
                return redirect(next_route, erp_slug=erp.slug)

            erp = form.save(commit=False)
            activite = form.cleaned_data.get("activite")
            erp.activite = activite
            erp.checked_up_to_date_at = datetime.datetime.now()
            erp.save(editor=request.user)

            if erp.has_miscellaneous_activity:
                ActivitySuggestion.objects.create(
                    name=form.cleaned_data["nouvelle_activite"],
                    erp=erp,
                    user=request.user,
                )
            messages.add_message(
                request,
                messages.SUCCESS,
                translate("Les données ont été enregistrées."),
            )

            if "publier" in request.POST and erp.published:
                return redirect(reverse("contrib_publication", kwargs={"erp_slug": erp.slug}))
            else:
                return redirect(next_route, erp_slug=erp.slug)
    else:
        form = forms.PublicErpAdminInfosForm(instance=erp, initial=initial)

    return render(
        request,
        template_name="contrib/1-admin-infos.html",
        context={
            "step": 1,
            "next_step_title": libelle_next,
            "contrib_steps_with_url": get_contrib_steps_with_url(erp.slug),
            "current_step_url": reverse("contrib_edit_infos", kwargs={"erp_slug": erp.slug}),
            "erp": erp,
            "form": form,
            "other_activity": Activite.objects.only("id").get(slug="autre"),
            "suggested_activity": None,
            "publier_route": reverse("contrib_publication", kwargs={"erp_slug": erp.slug}),
            # Zoom in/out is not permitted in edit mode as it would result into a position change of the cross
            "map_options": {
                "scrollWheelZoom": False,
                "gestureHandling": True,
            },
            "page_type": "contrib-form",
        },
    )


@login_required
@create_revision(request_creates_revision=lambda x: True)
def contrib_a_propos(request, erp_slug):
    erp = get_object_or_404(Erp, slug=erp_slug)
    if not erp.can_be_modified_by(request.user):
        return HttpResponseForbidden()

    initial = {
        "user_type": erp.user_type or Erp.USER_ROLE_PUBLIC,
        "rpa_exemption": erp.rpa_exemption,
    }
    is_erp_owner = erp.user_id == request.user.id
    is_from_import_and_has_no_user = erp.user_id is None and erp.user_type == "system"
    # The ERP had no user when the contribution started: either it still has none, or the
    # user was just assigned by a previous step's save while the profile has not been declared yet.
    is_taking_over_unowned_erp = is_from_import_and_has_no_user or (
        is_erp_owner and erp.user_type == Erp.USER_ROLE_SYSTEM
    )

    if request.method == "POST":
        if erp.has_accessibilite():
            accessibilite = erp.accessibilite
        else:
            accessibilite = None
        form = forms.PublicAProposForm(request.POST, instance=accessibilite, initial=initial)
        if form.is_valid():
            if is_erp_owner or is_from_import_and_has_no_user:
                erp.user_type = form.cleaned_data["user_type"]
            accessibilite = form.save(commit=False)
            accessibilite.erp = erp
            accessibilite.save()

            rpa_exemption = form.cleaned_data.get("rpa_exemption")
            if rpa_exemption in ("True", "False"):
                erp.rpa_exemption = rpa_exemption == "True"

            erp.save(editor=request.user)
            messages.add_message(
                request,
                messages.SUCCESS,
                translate("Les données ont été enregistrées."),
            )
            return redirect("contrib_transport", erp_slug=erp.slug)
    else:
        if hasattr(erp, "accessibilite"):
            form = forms.PublicAProposForm(instance=erp.accessibilite, initial=initial)
        else:
            form = forms.PublicAProposForm(instance=erp, initial=initial)
    return render(
        request,
        template_name="contrib/2-a-propos.html",
        context={
            "step": 2,
            "prev_route": reverse("contrib_edit_infos", kwargs={"erp_slug": erp.slug}),
            "next_step_title": schema.SECTION_TRANSPORT,
            "contrib_steps_with_url": get_contrib_steps_with_url(erp.slug),
            "current_step_url": reverse("contrib_a_propos", kwargs={"erp_slug": erp.slug}),
            "erp": erp,
            "form": form,
            "is_erp_owner": is_erp_owner,
            "is_from_import_and_has_no_user": is_from_import_and_has_no_user,
            "is_taking_over_unowned_erp": is_taking_over_unowned_erp,
            "publier_route": reverse("contrib_publication", kwargs={"erp_slug": erp.slug}),
            "page_type": "contrib-form",
        },
    )


@login_required
def process_accessibilite_form(
    request,
    erp_slug,
    step,
    form_fields,
    template_name,
    redirect_route,
    current_step_url,
    prev_route=None,
    next_step_title=None,
):
    """
    Traitement générique des requêtes sur les formulaires d'accessibilité
    """

    erp = get_object_or_404(
        Erp.objects.select_related("accessibilite"),
        slug=erp_slug,
    )
    if not erp.can_be_modified_by(request.user):
        return HttpResponseForbidden()

    accessibilite = erp.accessibilite if hasattr(erp, "accessibilite") else None

    contrib_forms_list = get_contrib_forms_for_activity(erp.activite)
    if request.method == "POST":
        combined_form = CombinedAccessibiliteForm(
            contrib_forms_list, form_fields, request.POST, instance=accessibilite, user=request.user
        )
    else:
        if request.GET:
            combined_form = CombinedAccessibiliteForm(
                contrib_forms_list, form_fields, request.GET, instance=accessibilite, user=request.user
            )
        else:
            initial_data = {
                "entree_porte_presence": False
                if accessibilite and accessibilite.entree_porte_presence is False
                else True
            }

            combined_form = CombinedAccessibiliteForm(
                contrib_forms_list, form_fields, instance=accessibilite, initial=initial_data, user=request.user
            )

    if request.POST and combined_form.is_valid():
        accessibilite = combined_form.save(commit=False)
        accessibilite.erp = erp
        accessibilite.save()

        accessibilite.erp.checked_up_to_date_at = datetime.datetime.now()
        if accessibilite.erp.user is None:
            accessibilite.erp.user = request.user
        accessibilite.erp.save()

        combined_form.save_m2m()

        if "publier" in request.POST:
            return redirect(reverse("contrib_publication", kwargs={"erp_slug": erp.slug}))

        messages.add_message(request, messages.SUCCESS, translate("Les données ont été enregistrées."))
        return redirect(reverse(redirect_route, kwargs={"erp_slug": erp.slug}) + "#content")

    if prev_route:
        prev_route = reverse(prev_route, kwargs={"erp_slug": erp.slug})
    else:
        prev_route = None

    should_display_group_labels = not ActivitiesGroup.objects.filter(
        name__in=[
            ACTIVITY_GROUPS["SCHOOL"],
            ACTIVITY_GROUPS["POLLING_STATION"],
            ACTIVITY_GROUPS["HEALTHCARE"],
            ACTIVITY_GROUPS["SPORTS_EQUIPMENT"],
        ],
        activities=erp.activite,
    ).exists()

    return render(
        request,
        template_name=template_name,
        context={
            "step": step,
            "next_step_title": next_step_title,
            "current_step_url": current_step_url,
            "contrib_steps_with_url": get_contrib_steps_with_url(erp.slug),
            "erp": erp,
            "form": combined_form,
            "accessibilite": accessibilite,
            "publier_route": reverse("contrib_publication", kwargs={"erp_slug": erp.slug}),
            "prev_route": prev_route,
            "page_type": "contrib-form",
            "should_display_group_labels": should_display_group_labels,
        },
    )


@login_required
@create_revision(request_creates_revision=lambda x: True)
def contrib_transport(request, erp_slug):
    erp = get_object_or_404(Erp, slug=erp_slug)
    if not erp.can_be_modified_by(request.user):
        return HttpResponseForbidden()

    if erp.user_id == request.user.id:
        prev_route = "contrib_a_propos"
    else:
        prev_route = "contrib_edit_infos"

    return process_accessibilite_form(
        request,
        erp_slug,
        3,
        schema.get_section_fields(schema.SECTION_TRANSPORT),
        "contrib/3-transport.html",
        "contrib_exterieur",
        prev_route=prev_route,
        next_step_title=schema.SECTION_CHEMINEMENT_EXT,
        current_step_url=reverse("contrib_transport", kwargs={"erp_slug": erp_slug}),
    )


@login_required
@create_revision(request_creates_revision=lambda x: True)
def contrib_exterieur(request, erp_slug):
    return process_accessibilite_form(
        request,
        erp_slug,
        4,
        schema.get_section_fields(schema.SECTION_CHEMINEMENT_EXT),
        "contrib/4-exterieur.html",
        "contrib_entree",
        prev_route="contrib_transport",
        next_step_title=schema.SECTION_ENTREE,
        current_step_url=reverse("contrib_exterieur", kwargs={"erp_slug": erp_slug}),
    )


@login_required
@create_revision(request_creates_revision=lambda x: True)
def contrib_entree(request, erp_slug):
    return process_accessibilite_form(
        request,
        erp_slug,
        5,
        schema.get_section_fields(schema.SECTION_ENTREE),
        "contrib/5-entree.html",
        "contrib_accueil",
        prev_route="contrib_exterieur",
        next_step_title=schema.SECTION_ACCUEIL,
        current_step_url=reverse("contrib_entree", kwargs={"erp_slug": erp_slug}),
    )


@login_required
@create_revision(request_creates_revision=lambda x: True)
def contrib_accueil(request, erp_slug):
    return process_accessibilite_form(
        request,
        erp_slug,
        6,
        schema.get_section_fields(schema.SECTION_ACCUEIL),
        "contrib/6-accueil.html",
        "contrib_commentaire",
        prev_route="contrib_entree",
        next_step_title=schema.SECTION_COMMENTAIRE,
        current_step_url=reverse("contrib_accueil", kwargs={"erp_slug": erp_slug}),
    )


def ensure_min_nb_answers(request, erp):
    if erp.published:
        return True

    forms_for_activity = get_contrib_forms_for_activity(erp.activite)

    form_fields = {field for form_class in forms_for_activity for field in form_class.base_fields.keys()}

    root_fields = [field for field in form_fields if schema.FIELDS.get(field, {}).get("root") is True]

    if "entree_porte_presence" in root_fields:
        root_fields.remove("entree_porte_presence")

    nb_filled_in_fields = sum(getattr(erp.accessibilite, attr) not in (None, [], "") for attr in root_fields)

    if nb_filled_in_fields >= settings.MIN_NB_ANSWERS_IN_CONTRIB:
        return True

    messages.add_message(
        request,
        messages.ERROR,
        translate("Vous n'avez pas fourni assez d'infos d'accessibilité. Votre établissement ne peut pas être publié."),
    )
    return False


@login_required
@create_revision(request_creates_revision=lambda x: True)
def contrib_commentaire(request, erp_slug):
    return process_accessibilite_form(
        request,
        erp_slug,
        7,
        schema.get_section_fields(schema.SECTION_COMMENTAIRE),
        "contrib/7-commentaire.html",
        "contrib_publication",
        prev_route="contrib_accueil",
        next_step_title=None,
        current_step_url=reverse("contrib_commentaire", kwargs={"erp_slug": erp_slug}),
    )


@login_required
@create_revision(request_creates_revision=lambda x: True)
def contrib_publication(request, erp_slug):
    erp = get_object_or_404(Erp, slug=erp_slug)
    if not erp.can_be_modified_by(request.user):
        return HttpResponseForbidden()

    referer = "/"
    if url_has_allowed_host_and_scheme(request.META.get("HTTP_REFERER") or "", allowed_hosts=settings.ALLOWED_HOSTS):
        referer = request.META.get("HTTP_REFERER") or "/"

    if not ensure_min_nb_answers(request, erp):
        return redirect(referer)

    if request.method == "POST":
        form = forms.PublicPublicationForm(request.POST, instance=erp)
    else:
        form = forms.PublicPublicationForm(request.GET or {"published": True}, instance=erp)

    if form.is_valid():
        erp = form.save()
        if erp.user is None:
            erp.user = request.user
            erp.save()

        ErpSubscription.subscribe(erp, erp.user)
        messages.add_message(request, messages.SUCCESS, translate("Les données ont été sauvegardées."))
        if erp.published:
            # Suppress old draft matching this ERP + send email notification
            for draft in Erp.objects.find_duplicate(
                numero=erp.numero,
                commune=erp.commune,
                activite=erp.activite,
                voie=erp.voie,
                lieu_dit=erp.lieu_dit,
                published=False,
            ).all():
                if not draft.user:
                    continue

                context = {"draft_nom": draft.nom, "commune": draft.commune, "erp_url": erp.get_absolute_uri()}
                BrevoMailer().send_email(to_list=draft.user.email, template="draft_deleted", context=context)
                draft.delete()

            redirect_url = erp.get_success_url()
        elif erp.user == request.user:
            redirect_url = reverse("mes_erps")
        else:
            redirect_url = reverse("mes_contributions")

        return redirect(redirect_url)

    return render(
        request,
        template_name="contrib/8-publication.html",
        context={
            "step": 8,
            "next_step_title": None,
            "erp": erp,
            "form": form,
            "prev_route": reverse("contrib_commentaire", kwargs={"erp_slug": erp.slug}),
        },
    )


@login_required
def contrib_completion_rate(request, erp_slug):
    erp = get_object_or_404(Erp, slug=erp_slug)
    if not erp.can_be_modified_by(request.user):
        return HttpResponseForbidden()

    return render(
        request,
        template_name="contrib/9-completion.html",
        context={
            "step": 9,
            "erp": erp,
            "page_type": "contrib-form",
        },
    )


@login_required
def mapicons(request):
    mapicons = [
        "abseiling",
        "accounting",
        "airport",
        "amusement-park",
        "aquarium",
        "archery",
        "architect",
        "armurerie",
        "art-gallery",
        "assistive-listening-system",
        "athletisme",
        "atm",
        "audio-description",
        "baby",
        "bakery",
        "baignoire",
        "bank",
        "bar",
        "baseball",
        "beauty-salon",
        "beer",
        "bicycle-store",
        "bicycling",
        "boat-ramp",
        "boat-tour",
        "boating",
        "bonbon",
        "book-store",
        "bottle",
        "bowling-alley",
        "braille",
        "building",
        "bus-station",
        "cafe",
        "cake",
        "campground",
        "canoe",
        "car-dealer",
        "car-learn",
        "car-rental",
        "car-repair",
        "car-wash",
        "casino",
        "cemetery",
        "chairlift",
        "chapeau",
        "chaussure",
        "cheese",
        "church",
        "cinema",
        "circle",
        "city-hall",
        "climbing",
        "clock",
        "closed-captioning",
        "clothing-store",
        "coffee",
        "compass",
        "computer",
        "convenience-store",
        "courthouse",
        "cow",
        "cross-country-skiing",
        "crosshairs",
        "dentist",
        "department-store",
        "diving",
        "doctor",
        "electrician",
        "electronics-store",
        "embassy",
        "enfant",
        "estomac",
        "expand",
        "female",
        "finance",
        "fire-station",
        "fish-cleaning",
        "fishing-pier",
        "fishing",
        "flocon",
        "florist",
        "food",
        "fullscreen",
        "funeral-home",
        "furniture-store",
        "gas-station",
        "general-contractor",
        "golf",
        "grocery-or-supermarket",
        "gym",
        "hair-care",
        "hardware-store",
        "health",
        "hindu-temple",
        "horse-riding",
        "hospital",
        "hotel",
        "ice-fishing",
        "ice-skating",
        "inline-skating",
        "insurance-agency",
        "jet-skiing",
        "jewelry-store",
        "jouet",
        "kayaking",
        "labo",
        "laundry",
        "lawyer",
        "library",
        "liquor-store",
        "local-government",
        "location-arrow",
        "locksmith",
        "lodging",
        "low-vision-access",
        "male",
        "mairie",
        "makeup",
        "market",
        "marianne",
        "marina",
        "meat",
        "mosque",
        "motobike-trail",
        "movie-rental",
        "movie-theater",
        "moving-company",
        "museum",
        "musique",
        "natural-feature",
        "night-club",
        "office-tourisme",
        "open-captioning",
        "ophtalmo",
        "optique",
        "painter",
        "panier",
        "parfum",
        "park",
        "parking",
        "pet-store",
        "pharmacy",
        "physiotherapist",
        "place-of-worship",
        "playground",
        "plumber",
        "point-of-interest",
        "police",
        "political",
        "pompier",
        "post-box",
        "post-office",
        "projection",
        "rafting",
        "real-estate-agency",
        "restaurant",
        "roofing-contractor",
        "route-pin",
        "route",
        "rv-park",
        "sailing",
        "school",
        "scuba-diving",
        "search",
        "shield",
        "shopping-mall",
        "sign-language",
        "skateboarding",
        "ski-jumping",
        "skiing",
        "sledding",
        "snow-shoeing",
        "snowboarding",
        "snowmobile",
        "spa",
        "sport",
        "square-pin",
        "square-rounded",
        "square",
        "stadium",
        "storage",
        "store",
        "subway-station",
        "surfing",
        "swimming",
        "synagogue",
        "tabac",
        "taxi-stand",
        "telephonie",
        "tennis",
        "theatre",
        "toilet",
        "trail-walking",
        "train-station",
        "traiteur",
        "transit-station",
        "travel-agency",
        "trees",
        "unisex",
        "university",
        "veterinary-care",
        "vaccin",
        "vase",
        "vegetables",
        "viewing",
        "volume-control-telephone",
        "walking",
        "waterskiing",
        "whale-watching",
        "wheelchair",
        "wind-surfing",
        "zoo",
    ]
    return render(request, "mapicons.html", context={"mapicons": mapicons})


def contrib_documentation(request):
    return render(
        request,
        "contrib/documentation.html",
        context={"sections": schema.get_documentation_fieldsets()},
    )


def _find_static_file_path(static_name):
    if found_path := finders.find(static_name):
        return found_path
    if staticfiles_storage.exists(static_name):
        return staticfiles_storage.path(static_name)
    return None


class LocalStaticURLFetcher(URLFetcher):
    def fetch(self, url, headers=None):
        static_root_url = f"{settings.SITE_ROOT_URL}{settings.STATIC_URL}"
        if url.startswith(static_root_url):
            static_name = urllib.parse.unquote(url[len(static_root_url) :].split("?")[0])
            if static_file_path := _find_static_file_path(static_name):
                return super().fetch(Path(static_file_path).as_uri(), headers)
        return super().fetch(url, headers)


def _describe_pdf_links(document, pdf):
    """Use the title of HTML links as description of the PDF links (read by screen readers), instead of the raw URL."""
    for page in document.pages:
        for *_, box in page.links:
            if box.link_annotation is not None and (title := box.element.get("title")):
                box.link_annotation["Contents"] = pydyf.String(title)


def generate_erp_rpa_pdf(request, commune, activite_slug, erp_slug):
    base_qs = (
        Erp.objects.select_related(
            "accessibilite",
            "activite",
            "user",
            "commune_ext",
        )
        .prefetch_related(
            "sources",
        )
        .published()
        .filter(slug=erp_slug)
    )

    erp = get_object_or_404(base_qs)

    erp_details_url = reverse(
        "commune_activite_erp",
        kwargs={
            "commune": commune,
            "activite_slug": activite_slug,
            "erp_slug": erp_slug,
        },
    )

    factory = qrcode.image.svg.SvgPathImage

    qr_code_url = f"{settings.SITE_ROOT_URL}{erp_details_url}"
    qr = qrcode.make(f"{qr_code_url}", image_factory=factory, box_size=7)

    stream = BytesIO()

    qr.save(stream)
    qr_code_data_uri = f"data:image/svg+xml;base64,{base64.b64encode(stream.getvalue()).decode('ascii')}"
    timestamps = erp.get_global_timestamps()

    groups = erp.activite.groups.all() if erp.activite else []
    should_display_education_accessibility_details = ACTIVITY_GROUPS["SCHOOL"] in [g.name for g in groups]
    should_display_large_establishments_accessibility_details = any(
        g.name in (ACTIVITY_GROUPS["LARGE_ESTABLISHMENTS"], ACTIVITY_GROUPS["SCHOOL"]) for g in groups
    )

    html_string = render_to_string(
        "erp/template_erp_rpa.html",
        {
            "erp": erp,
            "access": erp.accessibilite,
            "qr_code_data_uri": qr_code_data_uri,
            "qr_code_url": qr_code_url,
            "timestamps": timestamps,
            "should_display_education_accessibility_details": should_display_education_accessibility_details,
            "should_display_large_establishments_accessibility_details": should_display_large_establishments_accessibility_details,
        },
    )

    response = HttpResponse(content_type="application/pdf")
    response["Content-Disposition"] = 'inline; filename="rpa.pdf"'
    response["X-Robots-Tag"] = "noindex, nofollow"

    HTML(string=html_string, base_url=settings.SITE_ROOT_URL, url_fetcher=LocalStaticURLFetcher()).write_pdf(
        response, pdf_variant="pdf/ua-1", finisher=_describe_pdf_links
    )

    return response
