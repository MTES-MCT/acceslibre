from django.utils.translation import gettext as translate
from django.utils.translation import ngettext

from erp import schema
from erp.export.utils import map_list_from_schema


def get_parking_label(access):
    if access.stationnement_presence and access.stationnement_pmr:
        return translate("Stationnement adapté dans l'établissement")
    elif access.stationnement_ext_presence and access.stationnement_ext_pmr:
        return translate("Stationnement adapté à proximité")
    elif access.stationnement_ext_presence and access.stationnement_ext_pmr is False:
        return translate("Pas de stationnement adapté à proximité")

    return ""


def get_outside_path_label(access):
    if not access.cheminement_ext_presence:
        return ""

    if (
        access.cheminement_ext_plain_pied is True
        and access.stable_ground
        and access.easy_or_no_slope
        and access.little_or_no_camber
        and not access.cheminement_ext_retrecissement
    ):
        return translate("Chemin d'accès de plain pied")

    if (
        access.cheminement_ext_plain_pied is False
        and access.provide_stair_equipement
        and access.stable_ground
        and access.easy_or_no_slope
        and access.little_or_no_camber
        and not access.cheminement_ext_retrecissement
    ):
        equipement = translate("rampe") if access.has_ramp_exterior_path() else translate("ascenseur")
        return translate("Chemin rendu accessible (%s)") % (equipement)

    if (
        not access.stable_ground
        or not access.easy_or_no_slope
        or not access.little_or_no_camber
        or access.cheminement_ext_retrecissement
        or (not access.provide_stair_equipement and access.cheminement_ext_plain_pied is False)
    ):
        return translate("Difficulté sur le chemin d'accès")

    return ""


def get_entrance_label(access):
    if access.entree_plain_pied is True:
        if access.entrance_has_min_width:
            return translate("Entrée de plain pied")
        else:
            return translate("Entrée de plain pied mais étroite")

    if access.entree_plain_pied in (False, None) and access.entree_pmr is True:
        return translate("Entrée spécifique PMR")

    if access.entree_plain_pied is None:
        return ""

    if access.entree_ascenseur:
        if access.entrance_has_min_width:
            return translate("Accès à l'entrée par ascenseur")
        else:
            return translate("Entrée rendue accessible par ascenseur mais étroite")

    if access.entrance_has_ramp:
        if access.entrance_has_min_width:
            return translate("Accès à l'entrée par une rampe")
        else:
            return translate("Entrée rendue accessible par rampe mais étroite")

    label = translate("L'entrée n'est pas de plain-pied")
    if access.entree_aide_humaine is True:
        label += translate("\n Aide humaine possible")

    return label


def get_staff_label(access):
    if access.accueil_personnels == schema.PERSONNELS_AUCUN:
        return translate("Aucun personnel")
    elif access.accueil_personnels == schema.PERSONNELS_NON_FORMES:
        return translate("Personnel non formé")
    elif access.accueil_personnels == schema.PERSONNELS_FORMES:
        return translate("Personnel sensibilisé / formé")

    return ""


def get_sound_beacon_label(access):
    return translate("Balise sonore") if access.entree_balise_sonore else ""


def get_audiodescription_labels(access):
    labels = []
    if access.accueil_audiodescription_presence and access.accueil_audiodescription:
        labels = map_list_from_schema(
            schema.AUDIODESCRIPTION_CHOICES,
            access.accueil_audiodescription,
            verbose=True,
        )

    return labels


def get_deaf_equipment_labels(access):
    labels = []
    if access.accueil_equipements_malentendants_presence and access.accueil_equipements_malentendants:
        labels = map_list_from_schema(
            schema.EQUIPEMENT_MALENTENDANT_CHOICES,
            access.accueil_equipements_malentendants,
            verbose=True,
        )
    return labels


def get_wc_label(access):
    if access.sanitaires_presence and access.sanitaires_adaptes:
        return translate("Sanitaire adapté")
    elif access.sanitaires_presence and not access.sanitaires_adaptes:
        return translate("Sanitaire non adapté")
    return ""


def get_room_accessible_label(access):
    if access.accueil_chambre_nombre_accessibles is None:
        return ""

    if access.accueil_chambre_nombre_accessibles == 0:
        return translate("Pas de chambre accessible")

    return ngettext(
        "%(count)d chambre accessible", "%(count)d chambres accessibles", access.accueil_chambre_nombre_accessibles
    ) % {"count": access.accueil_chambre_nombre_accessibles}


def get_accueil_classes(access):
    if access.accueil_classes_accessibilite == schema.ACCUEIL_CLASSES_NON_ACCESSIBLE:
        return translate("Aucune salle de classe n'est accessible")
    if access.accueil_classes_accessibilite == schema.ACCUEIL_CLASSES_ACCESSIBILITE_PARTIELLE:
        return translate("Au moins une salle de classe est accessible")
    if access.accueil_classes_accessibilite == schema.ACCUEIL_CLASSES_TOUTES_ACCESSIBLES:
        return translate("Toutes les salles de classes sont accessibles")
    return None


def get_accueil_ascenseur_etage(access):
    if access.accueil_ascenseur_etage == schema.ACCUEIL_ASCENSEUR_ETAGE_PAS_ETAGE_OUVERT_PUBLIC:
        # Nothing to display in the widget when there is no floor open to the public
        return None
    if access.accueil_ascenseur_etage == schema.ACCUEIL_ASCENSEUR_ETAGE_NON:
        return translate("Étages non desservis par un ascenseur")
    if access.accueil_ascenseur_etage_pmr is True:
        return translate("Étages desservis par un ascenseur PMR")
    if access.accueil_ascenseur_etage_pmr is False:
        return translate("Étages desservis par un ascenseur non PMR")
    if access.accueil_ascenseur_etage == schema.ACCUEIL_ASCENSEUR_ETAGE_OUI:
        return translate("Étages desservis par un ascenseur")
    return None


def get_soignant_label(access):
    if access.accueil_soignant is False:
        return translate("Soignant non sensibilisé au handicap")
    if access.accueil_soignant is not True:
        return ""

    short_label_by_experience = {
        schema.ACCUEIL_SOIGNANT_EXPERIENCE_AUDITIF: translate("auditif"),
        schema.ACCUEIL_SOIGNANT_EXPERIENCE_VISUEL: translate("visuel"),
        schema.ACCUEIL_SOIGNANT_EXPERIENCE_MOTEUR: translate("moteur"),
        schema.ACCUEIL_SOIGNANT_EXPERIENCE_MENTAL: translate("mental"),
        schema.ACCUEIL_SOIGNANT_EXPERIENCE_PSYCHIQUE: translate("psychique"),
        schema.ACCUEIL_SOIGNANT_EXPERIENCE_COGNITIF: translate("cognitif"),
    }
    experiences = [
        short_label
        for experience, short_label in short_label_by_experience.items()
        if experience in (access.accueil_soignant_experience or [])
    ]
    if not experiences:
        return translate("Soignant sensibilisé au handicap")

    return translate("Soignant sensibilisé au handicap : %s") % ", ".join(experiences)


def get_salle_consultation_label(access):
    if access.accueil_salle_consultation_accessible is True:
        return translate("Salle de consultation accessible aux fauteuils roulants")
    if access.accueil_salle_consultation_accessible is False:
        if access.accueil_consultation_domicile is True:
            return translate("Salle de consultation non accessible. Consultations à domicile possibles.")
        return translate("Salle de consultation non accessible")
    return ""


def get_aire_de_jeux_label(access):
    if access.accueil_aire_de_jeux is True:
        return translate("Aire de jeux accessible")
    if access.accueil_aire_de_jeux is False:
        return translate("Aire de jeux non accessible")
    return ""


def get_tribunes_label(access):
    if access.accueil_tribunes_presence is False:
        return translate("Pas de tribune")
    if access.accueil_tribunes_presence is not True or access.accueil_tribunes_places is None:
        return ""

    nb_places = access.accueil_tribunes_places
    if nb_places == 0:
        return translate("Tribunes non accessibles aux personnes en fauteuil roulant")

    nb_accompagnants = access.accueil_tribunes_places_avec_accompagnants
    if nb_accompagnants is None:
        text = ngettext(
            "%(count)d place accessible aux personnes en fauteuils",
            "%(count)d places accessibles aux personnes en fauteuils",
            nb_places,
        )
    elif nb_accompagnants == 0:
        text = ngettext(
            "%(count)d place accessible aux personnes en fauteuils sans place accompagnant",
            "%(count)d places accessibles aux personnes en fauteuils sans place accompagnant",
            nb_places,
        )
    elif nb_accompagnants == 1:
        text = ngettext(
            "%(count)d place accessible avec 1 place accompagnant",
            "%(count)d places accessibles avec 1 place accompagnant",
            nb_places,
        )
    else:
        text = ngettext(
            "%(count)d place accessible avec places accompagnants",
            "%(count)d places accessibles avec places accompagnants",
            nb_places,
        )
    return text % {"count": nb_places}


def get_vestiaires_label(access):
    if access.accueil_vestiaires is True:
        return translate("Vestiaires accessibles")
    if access.accueil_vestiaires is False:
        return translate("Vestiaires non accessibles")
    return ""


def get_douches_label(access):
    individuelles_adaptees = access.accueil_douches_individuelles_adaptees
    if individuelles_adaptees is True:
        return translate("Douches individuelles accessibles")

    # Individual showers not accessible or unknown: fall back on collective showers.
    if access.accueil_douches_collectives_adaptees is True:
        return translate("Douches collectives accessibles")
    if access.accueil_douches_collectives_adaptees is False:
        return translate("Douches non accessibles")
    # No collective showers is only conclusive when individual showers are known not to be accessible.
    if access.accueil_douches_collectives is False and individuelles_adaptees is False:
        return translate("Douches non accessibles")
    return ""
