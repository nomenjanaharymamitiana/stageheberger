import io
import logging
import shutil
import subprocess
from typing import Optional

import pytesseract
from pdf2image import convert_from_bytes
from PIL import Image, ImageOps
from pypdf import PdfReader

logger = logging.getLogger(__name__)

# Configuration
MAX_PAGES = 100
MAX_PAGES_OCR = 25
MAX_TEXTE = 25000
MIN_TEXTE_PAGE = 40
OCR_DPI = 160
OCR_MAX_WIDTH = 1600
OCR_TIMEOUT = 90
OCR_LANG = "fra"

# Détection des exécutables système
TESSERACT_PATH = shutil.which("tesseract")
POPPLER_PATH = shutil.which("pdftoppm")
_LANGUES_CACHE: Optional[list[str]] = None

if TESSERACT_PATH:
    pytesseract.pytesseract.tesseract_cmd = TESSERACT_PATH


def _get_langues_ocr(force_refresh: bool = False) -> list[str]:
    """Récupère les langues Tesseract disponibles avec mise en cache."""
    global _LANGUES_CACHE
    if _LANGUES_CACHE is not None and not force_refresh:
        return _LANGUES_CACHE
    if not TESSERACT_PATH:
        return []
    langues = pytesseract.get_languages(config="")
    _LANGUES_CACHE = list(langues)
    return _LANGUES_CACHE


def _preparer_image_ocr(image: Image.Image) -> Image.Image:
    """Optimise l'image pour accélérer Tesseract et limiter la RAM."""
    image_gris = image.convert("L")
    if image_gris.width > OCR_MAX_WIDTH:
        ratio = OCR_MAX_WIDTH / float(image_gris.width)
        nouvelle_hauteur = max(1, int(image_gris.height * ratio))
        image_gris = image_gris.resize(
            (OCR_MAX_WIDTH, nouvelle_hauteur),
            Image.Resampling.LANCZOS,
        )
    # Légère normalisation du contraste pour les scans pâles
    return ImageOps.autocontrast(image_gris, cutoff=1)


def verifier_environnement_ocr():
    """Vérifie la présence de Tesseract, Poppler et des langues OCR."""
    logger.info("========== DIAGNOSTIC OCR ==========")
    logger.info("Tesseract : %s", TESSERACT_PATH)
    logger.info("Poppler : %s", POPPLER_PATH)

    if not TESSERACT_PATH:
        logger.error("Tesseract est introuvable.")
        return

    try:
        resultat = subprocess.run(
            [TESSERACT_PATH, "--version"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        version = resultat.stdout.splitlines()
        if version:
            logger.info("Version Tesseract : %s", version[0])

        langues = _get_langues_ocr(force_refresh=True)
        logger.info("Langues OCR disponibles : %s", langues)

        if OCR_LANG not in langues:
            logger.warning("La langue (%s) est absente.", OCR_LANG)

    except Exception:
        logger.exception("Erreur pendant le diagnostic Tesseract.")

    if not POPPLER_PATH:
        logger.error("Poppler est introuvable.")

    logger.info("========== FIN DIAGNOSTIC OCR ==========")


def extraire_texte_pdf(pdf_bytes: bytes) -> str:
    """Extrait le texte d'un PDF et utilise l'OCR pour les pages scannées."""
    if not pdf_bytes or not pdf_bytes.startswith(b"%PDF-"):
        raise ValueError("Le fichier PDF est invalide.")

    try:
        lecteur = PdfReader(io.BytesIO(pdf_bytes))
    except Exception as erreur:
        logger.exception("Impossible de lire le PDF.")
        raise ValueError("Impossible de lire ce fichier PDF.") from erreur

    if lecteur.is_encrypted:
        raise ValueError("Le PDF est protégé par un mot de passe.")

    nombre_pages = len(lecteur.pages)
    if nombre_pages == 0:
        raise ValueError("Le PDF ne contient aucune page.")

    if nombre_pages > MAX_PAGES:
        raise ValueError(
            f"Le PDF contient {nombre_pages} pages. "
            f"La limite est de {MAX_PAGES} pages."
        )

    logger.info("Début extraction : %s page(s).", nombre_pages)

    # Stockage par numéro de page pour garder l'ordre naturel sans tri fragile
    blocs_par_page: dict[int, str] = {}
    pages_a_ocr: list[int] = []

    for numero, page in enumerate(lecteur.pages, start=1):
        try:
            texte = (page.extract_text() or "").strip()
        except Exception:
            logger.exception("Erreur extraction page %s.", numero)
            texte = ""

        if len(texte) >= MIN_TEXTE_PAGE:
            blocs_par_page[numero] = f"--- Page {numero} ---\n{texte}"
        else:
            pages_a_ocr.append(numero)

    if len(pages_a_ocr) > MAX_PAGES_OCR:
        raise ValueError(
            f"{len(pages_a_ocr)} pages nécessitent un OCR. "
            f"La limite est de {MAX_PAGES_OCR} pages."
        )

    if pages_a_ocr:
        if not TESSERACT_PATH:
            raise RuntimeError("Tesseract OCR n'est pas installé sur le serveur.")
        if not POPPLER_PATH:
            raise RuntimeError("Poppler n'est pas installé sur le serveur.")

        try:
            langues = _get_langues_ocr()
        except Exception as erreur:
            logger.exception("Impossible de vérifier les langues OCR.")
            raise RuntimeError(
                "Impossible de vérifier les langues de Tesseract."
            ) from erreur

        if OCR_LANG not in langues:
            raise RuntimeError(f"Langue OCR manquante : {OCR_LANG}")

    for numero in pages_a_ocr:
        # Si le texte accumulé dépasse déjà largement MAX_TEXTE, on évite de surcharger le CPU
        longueur_actuelle = sum(len(v) for v in blocs_par_page.values())
        if longueur_actuelle >= MAX_TEXTE:
            logger.info(
                "Limite MAX_TEXTE (%s) atteinte avant OCR page %s, arrêt anticipé.",
                MAX_TEXTE,
                numero,
            )
            break

        images = []
        image_preparee = None

        try:
            logger.info("OCR de la page %s.", numero)
            images = convert_from_bytes(
                pdf_bytes,
                first_page=numero,
                last_page=numero,
                dpi=OCR_DPI,
                fmt="png",
                thread_count=1,
                timeout=OCR_TIMEOUT,
            )

            if not images:
                logger.warning("Impossible de convertir la page %s.", numero)
                continue

            image_preparee = _preparer_image_ocr(images[0])
            texte_ocr = pytesseract.image_to_string(
                image_preparee,
                lang=OCR_LANG,
                config="--oem 1 --psm 3",
                timeout=OCR_TIMEOUT,
            ).strip()

            if texte_ocr:
                blocs_par_page[numero] = f"--- Page {numero} (OCR) ---\n{texte_ocr}"
                logger.info("OCR réussi page %s.", numero)
            else:
                logger.warning("Aucun texte détecté page %s.", numero)

        except Exception:
            logger.exception("Échec OCR page %s.", numero)

        finally:
            if image_preparee is not None:
                image_preparee.close()
            for image in images:
                image.close()

    if not blocs_par_page:
        raise ValueError(
            "Aucun texte exploitable n'a été trouvé dans ce PDF."
        )

    textes_ordonnes = [blocs_par_page[num] for num in sorted(blocs_par_page)]
    texte_final = "\n\n".join(textes_ordonnes).strip()[:MAX_TEXTE]

    logger.info("Extraction terminée : %s caractères.", len(texte_final))
    return texte_final