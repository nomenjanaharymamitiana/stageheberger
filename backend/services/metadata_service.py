import re


def _est_precede_de_vu(texte: str, debut_match: int) -> bool:
    """Vérifie si le motif trouvé fait partie d'un 'Vu la / Vu le / Vu l''."""
    extrait_avant = texte[max(0, debut_match - 20):debut_match].lower()
    extrait_avant = re.sub(r"\s+", " ", extrait_avant).strip()
    return bool(
        re.search(r"\bvu\s+(?:la|le|les|l')\s*$", extrait_avant)
    )


def extraire_metadonnees(texte: str) -> dict:
    """
    Extrait les métadonnées principales d'un document administratif.

    Retourne :
        num_ref     : numéro de référence
        title       : titre complet du document (de 'portant ...' jusqu'à la fin de l'objet)
        cat         : catégorie
        annee_redac : année de rédaction
    """

    resultat = {
        "num_ref": None,
        "title": None,
        "cat": None,
        "annee_redac": None,
    }

    if not texte or not texte.strip():
        return resultat

    # Normaliser les sauts de ligne et les espaces horizontaux
    texte_nettoye = texte.replace("\r\n", "\n").replace("\r", "\n")
    texte_nettoye = re.sub(r"[ \t]+", " ", texte_nettoye)

    # -----------------------------------------------------
    # 1. NUMÉRO DE RÉFÉRENCE
    # Exemple : ARRETE N° 035-26 /REG/HM ou ARRETE 049-2026/REG/HM
    # -----------------------------------------------------

    pattern_reference = (
        r"(?:ARR[ÊE]T[ÉE]|D[ÉE]CISION|ORDONNANCE)"
        r"(?:\s+N[°ºo]?)?\s*"
        r"([0-9]{1,5}\s*-\s*[0-9]{2,4}"
        r"(?:\s*/\s*[A-ZÀ-ÖØ-Ý0-9_-]+)+)"
    )

    match_reference = re.search(
        pattern_reference,
        texte_nettoye,
        flags=re.IGNORECASE,
    )

    if match_reference:
        ref_propre = re.sub(r"\s+", " ", match_reference.group(1).strip())
        ref_propre = re.sub(r"\s*/\s*", "/", ref_propre)
        resultat["num_ref"] = ref_propre

    # -----------------------------------------------------
    # 2. TITRE COMPLET DU DOCUMENT
    # Capture de "portant ..." (ou autre mot-clé d'objet)
    # jusqu'au point final de l'objet, en fusionnant toutes
    # les lignes qui le composent.
    # -----------------------------------------------------

    mots_cles_titre = (
        "portant",
        "relatif",
        "relative",
        "fixant",
        "autorisant",
        "approuvant",
        "nommant",
        "nomination",
    )

    mots_cles_regex = "|".join(re.escape(m) for m in mots_cles_titre)

    pattern_titre = (
        rf"\b({mots_cles_regex})\b"
        r"(.+?)"
        r"(?:\.(?:\s|$)|\n\s*(?:LE\s+CHEF|VU\s+LA|VU\s+LE|VU\s+L'|ARTICLE\s+1|ARTICLE\s+PREMIER))"
    )

    match_choisi = None
    premier_match = None

    for match in re.finditer(
        pattern_titre,
        texte_nettoye,
        flags=re.IGNORECASE | re.DOTALL,
    ):
        if premier_match is None:
            premier_match = match

        if not _est_precede_de_vu(texte_nettoye, match.start()):
            match_choisi = match
            break

    if match_choisi is None:
        match_choisi = premier_match

    if match_choisi:
        titre_complet = f"{match_choisi.group(1)}{match_choisi.group(2)}."
        titre_complet = re.sub(r"\s+", " ", titre_complet).strip()
        titre_complet = re.sub(r"\.\.+", ".", titre_complet)

        if 10 <= len(titre_complet) <= 600:
            resultat["title"] = titre_complet

    # -----------------------------------------------------
    # 3. CATÉGORIE
    # Les catégories doivent correspondre aux valeurs
    # autorisées par le formulaire React.
    # -----------------------------------------------------

    texte_minuscule = texte_nettoye.lower()

    if any(
        mot in texte_minuscule
        for mot in (
            "portant nomination",
            "nomination d'un",
            "nomination d'une",
            "nomination du",
            "nomination de",
            "nommant ",
        )
    ):
        resultat["cat"] = "Nomination"

    elif any(
        mot in texte_minuscule
        for mot in (
            "budget",
            "financement",
            "dépense",
            "depense",
            "crédit budgétaire",
            "crédit",
            "comptable",
            "caisse d'avances",
        )
    ):
        resultat["cat"] = "Finance"

    elif any(
        mot in texte_minuscule
        for mot in (
            "développement",
            "developpement",
            "projet de développement",
            "projet de developpement",
            "aménagement",
            "amenagement",
        )
    ):
        resultat["cat"] = "Développement"

    # -----------------------------------------------------
    # 4. ANNÉE DE RÉDACTION
    # Priorité à une année présente dans le numéro de référence.
    # Exemple : 035-26/REG/HM -> 2026
    # -----------------------------------------------------

    if resultat["num_ref"]:
        match_annee_ref = re.search(
            r"-\s*(\d{2,4})(?:\s*/|$)",
            resultat["num_ref"],
        )

        if match_annee_ref:
            annee = match_annee_ref.group(1)

            if len(annee) == 2:
                annee = "20" + annee

            resultat["annee_redac"] = annee

    if not resultat["annee_redac"]:
        annees = re.findall(r"\b(19\d{2}|20\d{2})\b", texte_nettoye)
        if annees:
            resultat["annee_redac"] = None

    return resultat