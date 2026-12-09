from django.conf import settings
from django.contrib.auth.models import User
from django.utils.translation import gettext as translate
from rest_framework import serializers
from rest_framework_gis.serializers import GeoFeatureModelSerializer

from erp import schema
from erp.models import Accessibilite, Activite, Erp, ExternalSource
from erp.widget_utils import (
    get_accueil_ascenseur_etage,
    get_accueil_classes,
    get_aire_de_jeux_label,
    get_audiodescription_labels,
    get_deaf_equipment_labels,
    get_douches_label,
    get_entrance_label,
    get_outside_path_label,
    get_parking_label,
    get_room_accessible_label,
    get_salle_consultation_label,
    get_soignant_label,
    get_sound_beacon_label,
    get_staff_label,
    get_tribunes_label,
    get_vestiaires_label,
    get_wc_label,
)

# Useful docs:
# - extra fields: https://stackoverflow.com/a/36697562/330911
# - extra property field: https://stackoverflow.com/questions/17066074/modelserializer-using-model-property#comment89003163_17066237
# - relation serialization: https://www.django-rest-framework.org/api-guide/relations/#slugrelatedfield
# - hyperlinked relation: https://www.django-rest-framework.org/api-guide/relations/#hyperlinkedidentityfield
# - custom JSON object representation (Solution 2): https://stackoverflow.com/a/56826004/330911
# - distance field serialization: https://stackoverflow.com/a/53307290/330911


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ("username",)


class AccessibiliteSerializer(serializers.HyperlinkedModelSerializer):
    """This is neat."""

    class Meta:
        model = Accessibilite
        exclude = ("created_at", "updated_at", "completion_rate")

    erp = serializers.HyperlinkedRelatedField(lookup_field="slug", many=False, read_only=True, view_name="erp-detail")

    def _readable_value(self, source, instance, repr, field, section):
        repr["readable_fields"].append(field)
        if schema.get_type(field) == "boolean":
            if source[field] is True:
                repr["datas"][section][field] = schema.get_help_text_ui(field)
            elif source[field] is False:
                repr["datas"][section][field] = schema.get_help_text_ui_neg(field)
            else:
                repr["datas"][section][field] = None
        else:
            repr["datas"][section][field] = "{} : {}".format(
                schema.get_help_text_ui(field),
                schema.get_human_readable_value(field, getattr(instance, field)),
            )

    def to_representation(self, instance):
        request = self.context.get("request")
        clean = request and request.GET.get("clean") == "true"
        readable = request and request.GET.get("readable") == "true"
        # see https://stackoverflow.com/a/56826004/330911
        # TODO: option pour filtrer les valeurs nulles
        source = super().to_representation(instance)
        repr = {"url": source["url"], "erp": source["erp"]}
        if readable:
            repr["readable_fields"] = []
            repr["datas"] = {}
        for section, data in schema.get_api_fieldsets().items():
            if readable:
                repr["datas"][section] = {}
            else:
                repr[section] = {}
            for field in data["fields"]:
                # clean up empty fields
                if clean and source[field] in (None, [], ""):
                    continue
                if readable:
                    self._readable_value(source, instance, repr, field, section)
                else:
                    repr[section][field] = source[field]

        if "commentaire" in repr:
            comm_field = repr["commentaire"]
        else:
            comm_field = repr["datas"]["commentaire"]
        try:
            comm_field = comm_field["commentaire"]
        except KeyError:
            del comm_field
        # remove section if entirely empty
        if readable and clean:
            repr["datas"] = dict((key, section) for key, section in repr["datas"].items() if section != {})
        if clean:
            return dict((key, section) for key, section in repr.items() if section != {})
        return repr


def accessibilite_schema_field(field_id):
    """Schema-only field matching the value returned by the accessibility serializer."""
    field_type = schema.get_type(field_id)
    help_text = schema.get_label(field_id)
    if field_type == "boolean":
        return serializers.BooleanField(allow_null=True, read_only=True, help_text=help_text)
    if field_type == "number":
        return serializers.IntegerField(allow_null=True, read_only=True, help_text=help_text)
    if field_type == "array":
        return serializers.ListField(
            child=serializers.CharField(allow_blank=True),
            allow_null=True,
            read_only=True,
            help_text=help_text,
        )
    return serializers.CharField(allow_blank=True, allow_null=True, read_only=True, help_text=help_text)


class AccessibiliteSectionSchemaSerializer(serializers.Serializer):
    """Describes one accessibility section, ie. the fields grouped under the same section key."""

    def __init__(self, *args, section_id=None, **kwargs):
        self.section_id = section_id
        super().__init__(*args, **kwargs)

    def get_fields(self):
        fieldsets = schema.get_api_fieldsets()
        return {field_id: accessibilite_schema_field(field_id) for field_id in fieldsets[self.section_id]["fields"]}


class AccessibiliteSchemaSerializer(serializers.Serializer):
    """Describes the accessibility payload of an ERP, ie. the model fields grouped by section.

    The runtime serialization is done by `AccessibiliteSerializer`, which groups the fields by
    section in `to_representation`; this class only exists to document that shape in the OpenAPI
    schema (see `api.views.A4aAutoSchema.map_serializer`).
    """

    url = serializers.CharField(read_only=True)
    erp = serializers.CharField(read_only=True)

    def get_fields(self):
        fields = super().get_fields()
        for section_id, section in schema.get_api_fieldsets().items():
            fields[section_id] = AccessibiliteSectionSchemaSerializer(
                section_id=section_id, read_only=True, help_text=section["label"]
            )
        return fields


class ActiviteSerializer(serializers.HyperlinkedModelSerializer):
    class Meta:
        model = Activite
        fields = ("nom", "slug")
        lookup_field = "slug"
        extra_kwargs = {"url": {"lookup_field": "slug"}}


class ActiviteGeoSerializer(ActiviteSerializer):
    class Meta:
        model = Activite
        fields = ("nom", "vector_icon")


class ActiviteWithCountSerializer(serializers.HyperlinkedModelSerializer):
    class Meta:
        model = Activite
        fields = ["nom", "slug", "count"]
        lookup_field = "slug"
        extra_kwargs = {"url": {"lookup_field": "slug"}}

    count = serializers.IntegerField()


class ExternalSourceSerializer(serializers.HyperlinkedModelSerializer):
    class Meta:
        model = ExternalSource
        fields = ["id", "source", "source_id"]


class ErpSerializer(serializers.HyperlinkedModelSerializer):
    activite = ActiviteSerializer(many=False, read_only=True)
    adresse = serializers.ReadOnlyField()
    completion_rate = serializers.SerializerMethodField()
    distance = serializers.SerializerMethodField()
    web_url = serializers.SerializerMethodField()
    accessibilite = AccessibiliteSerializer(
        many=False,
        read_only=True,
        help_text=(
            "Accessibility data, grouped by section (`transport`, `cheminement_ext`, `entree`, "
            "`accueil`, `registre`, `conformite`, `commentaire`); see `/api/accessibilite/help/` "
            "for the meaning of each field. With `?readable=true`, the fields are returned under "
            "`datas` with human readable values."
        ),
    )
    sources = ExternalSourceSerializer(many=True, required=False, default=[])

    class Meta:
        model = Erp
        fields = (
            "url",
            "web_url",
            "uuid",
            "activite",
            "nom",
            "slug",
            "adresse",
            "commune",
            "code_insee",
            "code_postal",
            "geom",
            "ban_id",
            "siret",
            "telephone",
            "site_internet",
            "contact_email",
            "contact_url",
            "user_type",
            "accessibilite",
            "completion_rate",
            "distance",
            "source_id",
            "asp_id",
            "updated_at",
            "created_at",
            "published",
            "sources",
        )
        lookup_field = "slug"
        extra_kwargs = {"url": {"lookup_field": "slug"}}

    def get_completion_rate(self, obj):
        if not hasattr(obj, "accessibilite"):
            return None
        return obj.accessibilite.completion_rate

    def get_distance(self, obj):
        if hasattr(obj, "distance"):
            return obj.distance.m

    def get_web_url(self, obj):
        return self.context["request"].build_absolute_uri(obj.get_absolute_url())


class ErpXMLSerializer(ErpSerializer):
    latitude = serializers.SerializerMethodField()
    longitude = serializers.SerializerMethodField()
    adresse = serializers.SerializerMethodField()

    class Meta(ErpSerializer.Meta):
        model = Erp
        fields = tuple(f for f in ErpSerializer.Meta.fields if f != "geom") + ("latitude", "longitude")

    def get_latitude(self, obj):
        return obj.geom.y

    def get_longitude(self, obj):
        return obj.geom.x

    def get_adresse(self, obj):
        return obj.short_adresse


class ErpGeoSerializer(GeoFeatureModelSerializer):
    activite = ActiviteGeoSerializer(many=False, read_only=True)
    web_url = serializers.SerializerMethodField()
    completion_rate = serializers.SerializerMethodField()

    class Meta:
        model = Erp
        geo_field = "geom"

        fields = ("uuid", "nom", "adresse", "commune", "geom", "activite", "web_url", "completion_rate")

    def get_completion_rate(self, obj):
        if not hasattr(obj, "accessibilite"):
            return None
        return obj.accessibilite.completion_rate

    def get_web_url(self, obj):
        return obj.get_absolute_uri()


class WidgetSectionSerializer(serializers.Serializer):
    title = serializers.CharField()
    labels = serializers.ListField(child=serializers.CharField())
    icon = serializers.CharField()


class WidgetSerializer(serializers.Serializer):
    slug = serializers.CharField()
    created_at = serializers.DateTimeField()
    updated_at = serializers.DateTimeField()
    sections = serializers.SerializerMethodField()

    def get_sections(self, instance):
        access = instance.accessibilite
        sections = [
            {
                "title": translate("stationnement"),
                "labels": [get_parking_label(access)],
                "icon": f"{settings.SITE_ROOT_URL}/static/img/car.png",
            },
            {
                "title": translate("accès"),
                "labels": [label for label in [get_outside_path_label(access), get_entrance_label(access)] if label],
                "icon": f"{settings.SITE_ROOT_URL}/static/img/path.png",
            },
            {
                "title": translate("personnel"),
                "labels": [get_staff_label(access)],
                "icon": f"{settings.SITE_ROOT_URL}/static/img/people.png",
            },
            {
                "title": translate("balise sonore"),
                "labels": [get_sound_beacon_label(access)],
                "icon": f"{settings.SITE_ROOT_URL}/static/img/beacon_widget.png",
            },
            {
                "title": translate("audiodescription"),
                "labels": get_audiodescription_labels(access),
                "icon": f"{settings.SITE_ROOT_URL}/static/img/audiodescription.png",
            },
            {
                "title": translate("équipements sourd et malentendant"),
                "labels": get_deaf_equipment_labels(access),
                "icon": f"{settings.SITE_ROOT_URL}/static/img/assistive-listening-systems.png",
            },
            {
                "title": translate("sanitaire"),
                "labels": [get_wc_label(access)],
                "icon": f"{settings.SITE_ROOT_URL}/static/img/wc.png",
            },
            {
                "title": translate("chambres accessibles"),
                "labels": [get_room_accessible_label(access)],
                "icon": f"{settings.SITE_ROOT_URL}/static/img/chambre_accessible.png",
            },
            {
                "title": translate("ascenseur étage"),
                "labels": [get_accueil_ascenseur_etage(access)],
                "icon": f"{settings.SITE_ROOT_URL}/static/img/ascenseur_etage_pmr.png",
            },
            {
                "title": translate("accessibilité salle de classe"),
                "labels": [get_accueil_classes(access)],
                "icon": f"{settings.SITE_ROOT_URL}/static/img/accessibilite_salle_de_classe.png",
            },
            {
                "title": translate("soignant"),
                "labels": [get_soignant_label(access)],
                "icon": f"{settings.SITE_ROOT_URL}/static/img/soignant-widget.png",
            },
            {
                "title": translate("salle de consultation"),
                "labels": [get_salle_consultation_label(access)],
                "icon": f"{settings.SITE_ROOT_URL}/static/img/symbole-sante-widget.png",
            },
            {
                "title": translate("équipements sportifs"),
                "labels": [
                    get_aire_de_jeux_label(access),
                    get_tribunes_label(access),
                    get_vestiaires_label(access),
                    get_douches_label(access),
                ],
                "icon": f"{settings.SITE_ROOT_URL}/static/img/equipements-sportifs-widget.png",
            },
        ]

        for entry in sections:
            entry["labels"] = [label for label in entry["labels"] if label]

        return [entry for entry in sections if entry["labels"]]
