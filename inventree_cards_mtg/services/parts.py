"""Helpers shared by card and sealed part creation."""

import io
from typing import Optional
from urllib.parse import urlparse

import structlog
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile

from .. import constants as C
from .config import get_setting

logger = structlog.get_logger('inventree')

MAX_IMAGE_BYTES = 3 * 1024 * 1024


def find_part(**lookup):
    """Find a plugin-managed part by metadata values, e.g. find_part(kind='oracle', oracle_id=...)."""
    from part.models import Part

    filters = {f'metadata__{C.META_KEY}__{key}': value for key, value in lookup.items()}
    return Part.objects.filter(**filters).order_by('pk').first()


def save_part(part, name_candidates: list[str]):
    """Save a new part, trying alternative names / dropping the IPN on validation errors.

    InvenTree enforces unique (name, IPN, revision) and may enforce an IPN pattern;
    a card must still be registered if the user's instance rejects our choices.
    """
    errors = []
    ipn_candidates = [part.IPN, None] if part.IPN else [None]

    for name in name_candidates:
        for ipn in ipn_candidates:
            part.name = name[:100]
            part.IPN = ipn

            try:
                part.save()
                return part
            except ValidationError as exc:
                errors.append(exc)
                part.pk = None
            except TypeError:
                # InvenTree's IPN pattern check fails on a missing IPN
                errors.append(
                    ValidationError(
                        'The InvenTree IPN pattern (PART_IPN_REGEX) rejects the part '
                        f"'{name}': adjust the pattern to allow MtG parts"
                    )
                )
                part.pk = None

    raise errors[-1]


def set_parameters(part, values: dict):
    """Create or update parameters of a part ({template name: value})."""
    from common.models import Parameter, ParameterTemplate

    content_type = ContentType.objects.get_for_model(part.__class__)
    templates = {
        t.name: t for t in ParameterTemplate.objects.filter(name__in=list(values.keys()))
    }

    for name, value in values.items():
        template = templates.get(name)

        if template is None or value in (None, ''):
            continue

        data = str(value)[:500]

        parameter = Parameter.objects.filter(
            model_type=content_type, model_id=part.pk, template=template
        ).first()

        if parameter is None:
            Parameter.objects.create(
                model_type=content_type, model_id=part.pk, template=template, data=data
            )
        elif parameter.data != data:
            parameter.data = data
            parameter.save()


def image_size() -> Optional[str]:
    """The configured card image size, or None if images are disabled."""
    size = str(get_setting('IMAGE_SIZE', 'normal'))
    return None if size == 'none' else (size if size in ('normal', 'large') else 'normal')


def download_image(url: str) -> Optional[tuple[ContentFile, str]]:
    """Download a card image (only from the allowed Scryfall image host).

    Returns:
        (ContentFile, extension) or None on failure
    """
    from InvenTree.helpers_model import download_image_from_url

    parsed = urlparse(url or '')

    if parsed.scheme != 'https' or parsed.hostname not in C.ALLOWED_IMAGE_HOSTS:
        logger.warning('cards-mtg: refusing to download image from %s', url)
        return None

    try:
        image = download_image_from_url(
            url, timeout=15, user_agent=C.USER_AGENT, max_size=MAX_IMAGE_BYTES
        )
    except Exception as exc:
        logger.warning('cards-mtg: could not download image %s: %s', url, exc)
        return None

    if image is None:
        return None

    fmt = (image.format or 'JPEG').upper()

    if fmt not in ('JPEG', 'PNG', 'WEBP'):
        fmt = 'PNG'

    buffer = io.BytesIO()
    image.save(buffer, format=fmt)

    extension = {'JPEG': 'jpg', 'PNG': 'png', 'WEBP': 'webp'}[fmt]
    return ContentFile(buffer.getvalue()), extension


def attach_image(part, url: str, basename: str) -> bool:
    """Download an image and store it as the part image."""
    result = download_image(url)

    if result is None:
        return False

    content, extension = result

    try:
        part.image.save(f'{basename}.{extension}', content, save=True)
    except Exception as exc:
        logger.warning('cards-mtg: could not save image for part %s: %s', part.pk, exc)
        return False

    return True


def share_image(target, source) -> bool:
    """Let 'target' use the same image file as 'source' (if it has none)."""
    from part.models import Part

    if target.image or not source.image:
        return False

    Part.objects.filter(pk=target.pk).update(image=source.image.name)
    target.refresh_from_db()
    return True


def update_metadata(part, values: dict):
    """Merge values into the plugin metadata of a part (without a full save)."""
    from part.models import Part

    metadata = dict(part.metadata or {})
    info = dict(metadata.get(C.META_KEY) or {})
    info.update(values)
    metadata[C.META_KEY] = info

    Part.objects.filter(pk=part.pk).update(metadata=metadata)
    part.metadata = metadata


def part_summary(part) -> dict:
    """Small serializable description of a part for API responses."""
    info = (part.metadata or {}).get(C.META_KEY, {}) if part else {}

    return {
        'pk': part.pk,
        'name': part.name,
        'IPN': part.IPN,
        'thumbnail': image_url(part, 'thumbnail'),
        'image': image_url(part),
        'kind': info.get('kind'),
        'price': info.get('price'),
    }


def image_url(part, variation: Optional[str] = None) -> Optional[str]:
    """URL of the part image (or one of its variations), if any."""
    if not part or not part.image:
        return None

    try:
        if variation:
            return getattr(part.image, variation).url
        return part.image.url
    except Exception:
        return None
