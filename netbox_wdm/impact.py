"""Failure impact: the wavelength paths and circuits that ride on a set of channels.

This aggregates the persisted wavelength paths; it does not trace anything.
A node or module is on a path when one of its channels is, so equipment that
owns no channels (an amplifier, for example) cannot be attributed to a path
here. ``has_channels`` tells that case apart from a real "nothing affected".
"""

from __future__ import annotations

from typing import Any

from dcim.models import Module
from django.db.models import Prefetch, QuerySet

from .models import WdmChannel, WdmCircuit, WdmWavelengthPath, WdmWavelengthPathChannel


def channels_in_module(module: Module) -> QuerySet[WdmChannel]:
    """Channels lost with a module: its own, and those of every module installed inside it."""
    bays = module.module_bay.get_descendants(include_self=True).order_by()
    return WdmChannel.objects.filter(module__module_bay__in=bays)


def channel_impact(channels: QuerySet[WdmChannel], user: Any) -> dict[str, Any]:
    """Return the wavelength paths using any of the channels, and the circuits using those paths.

    Paths and circuits are each limited to what ``user`` may view, and so are
    the paths listed under each circuit.
    """
    affected_paths = WdmWavelengthPathChannel.objects.filter(channel__in=channels.order_by()).order_by().values("path")
    viewable_paths = WdmWavelengthPath.objects.restrict(user, "view").order_by("wavelength_nm", "pk")
    circuits = WdmCircuit.objects.restrict(user, "view").filter(wavelength_paths__in=affected_paths).distinct()

    return {
        "has_channels": channels.exists(),
        "wavelength_paths": viewable_paths.filter(pk__in=affected_paths),
        "circuits": circuits.prefetch_related(Prefetch("wavelength_paths", queryset=viewable_paths)),
    }
