from __future__ import annotations

from typing import Any

from dcim.models import (
    Device,
    DeviceType,
    FrontPort,
    FrontPortTemplate,
    Module,
    ModuleType,
    RearPort,
    RearPortTemplate,
)
from django import forms
from django.utils.translation import gettext_lazy as _
from netbox.forms import NetBoxModelBulkEditForm, NetBoxModelFilterSetForm, NetBoxModelForm, NetBoxModelImportForm
from tenancy.models import Tenant
from utilities.forms.fields import CommentField, DynamicModelChoiceField, DynamicModelMultipleChoiceField
from utilities.forms.rendering import FieldSet

from .choices import (
    WdmChannelStatusChoices,
    WdmCircuitStatusChoices,
    WdmGridChoices,
    WdmNodeTypeChoices,
)
from .models import (
    WdmChannel,
    WdmChannelPlan,
    WdmCircuit,
    WdmLinePort,
    WdmLinePortPlan,
    WdmNode,
    WdmProfile,
    WdmWavelengthPath,
)

# --- Dropdown scoping ---

# Re-renders the form when a parent field changes, so dependent dropdowns are scoped again server-side.
_RERENDER_ON_CHANGE = {"hx-get": ".", "hx-include": "#form_fields", "hx-target": "#form_fields"}


def _selected_object(form: forms.Form, field_name: str) -> Any:
    """The object currently chosen in a field (submitted or initial), or None."""
    if form.is_bound:
        value = form.data.get(form.add_prefix(field_name))
    else:
        value = form.initial.get(field_name)
    try:
        return form.fields[field_name].queryset.filter(pk=value).first()
    except (TypeError, ValueError):
        return None


def _scope_field(field: forms.Field, **filters: Any) -> None:
    """Apply the same filters to what a dropdown offers and to what the form accepts.

    Keys must name both a model lookup and a filter of the model's REST API filterset.
    """
    field.queryset = field.queryset.filter(**filters)
    # The API spells "has no value" as the string "null".
    field.widget.add_query_params({key: "null" if value is None else value for key, value in filters.items()})


class _NodeScopedFormMixin:
    """Scope the module dropdown to the node's device, and port dropdowns to the module."""

    port_fields: tuple[str, ...]

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        for field_name in ("wdm_node", "module"):
            self.fields[field_name].widget.attrs.update(_RERENDER_ON_CHANGE)
        node = _selected_object(self, "wdm_node")
        if node is None:
            return
        _scope_field(self.fields["module"], device_id=node.device_id)
        module = _selected_object(self, "module")
        for field_name in self.port_fields:
            # No module selected means the device's own ports, not every module's.
            _scope_field(self.fields[field_name], device_id=node.device_id, module_id=module.pk if module else None)


class _ProfileScopedFormMixin:
    """Scope port template dropdowns to the device type or module type of the profile."""

    template_fields: tuple[str, ...]

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["profile"].widget.attrs.update(_RERENDER_ON_CHANGE)
        profile = _selected_object(self, "profile")
        if profile is None:
            return
        if profile.device_type_id:
            anchor = {"device_type_id": profile.device_type_id}
        else:
            anchor = {"module_type_id": profile.module_type_id}
        for field_name in self.template_fields:
            _scope_field(self.fields[field_name], **anchor)


# --- WdmProfile ---


class WdmProfileForm(NetBoxModelForm):
    device_type = DynamicModelChoiceField(queryset=DeviceType.objects.all(), required=False, label=_("Device Type"))
    module_type = DynamicModelChoiceField(queryset=ModuleType.objects.all(), required=False, label=_("Module Type"))

    fieldsets = (
        FieldSet("device_type", "module_type", "node_type", "grid", "fiber_type", name=_("WDM Profile")),
        FieldSet("description", "tags", name=_("Additional")),
    )

    class Meta:
        model = WdmProfile
        fields = ("device_type", "module_type", "node_type", "grid", "fiber_type", "description", "tags")


class WdmProfileFilterForm(NetBoxModelFilterSetForm):
    model = WdmProfile
    node_type = forms.MultipleChoiceField(choices=WdmNodeTypeChoices, required=False)
    grid = forms.MultipleChoiceField(choices=WdmGridChoices, required=False)

    fieldsets = (
        FieldSet("q", "filter_id", "tag"),
        FieldSet("node_type", "grid", name=_("Attributes")),
    )


class WdmProfileImportForm(NetBoxModelImportForm):
    device_type = DynamicModelChoiceField(queryset=DeviceType.objects.all(), required=False)
    module_type = DynamicModelChoiceField(queryset=ModuleType.objects.all(), required=False)
    node_type = forms.ChoiceField(choices=WdmNodeTypeChoices)
    grid = forms.ChoiceField(choices=WdmGridChoices)

    class Meta:
        model = WdmProfile
        fields = ("device_type", "module_type", "node_type", "grid", "fiber_type", "description")


# --- WdmChannelPlan ---


class WdmChannelPlanForm(_ProfileScopedFormMixin, NetBoxModelForm):
    template_fields = ("mux_front_port_template", "demux_front_port_template")

    profile = DynamicModelChoiceField(queryset=WdmProfile.objects.all(), label=_("Profile"))
    mux_front_port_template = DynamicModelChoiceField(
        queryset=FrontPortTemplate.objects.all(), required=False, label=_("MUX Front Port Template")
    )
    demux_front_port_template = DynamicModelChoiceField(
        queryset=FrontPortTemplate.objects.all(), required=False, label=_("DEMUX Front Port Template")
    )

    fieldsets = (
        FieldSet(
            "profile",
            "grid_position",
            "wavelength_nm",
            "label",
            "mux_front_port_template",
            "demux_front_port_template",
            name=_("Channel Plan"),
        ),
        FieldSet("tags", name=_("Additional")),
    )

    class Meta:
        model = WdmChannelPlan
        fields = (
            "profile",
            "grid_position",
            "wavelength_nm",
            "label",
            "mux_front_port_template",
            "demux_front_port_template",
            "tags",
        )


# --- WdmLinePortPlan ---


class WdmLinePortPlanForm(_ProfileScopedFormMixin, NetBoxModelForm):
    template_fields = ("rear_port_template",)

    profile = DynamicModelChoiceField(queryset=WdmProfile.objects.all(), label=_("Profile"))
    rear_port_template = DynamicModelChoiceField(queryset=RearPortTemplate.objects.all(), label=_("Rear Port Template"))

    fieldsets = (
        FieldSet("profile", "rear_port_template", "direction", "role", name=_("Line Port Plan")),
        FieldSet("tags", name=_("Additional")),
    )

    class Meta:
        model = WdmLinePortPlan
        fields = ("profile", "rear_port_template", "direction", "role", "tags")


# --- WdmNode ---


class WdmNodeForm(NetBoxModelForm):
    device = DynamicModelChoiceField(queryset=Device.objects.all(), label=_("Device"))

    fieldsets = (
        FieldSet("device", "node_type", "grid", name=_("WDM Node")),
        FieldSet("description", "tags", name=_("Additional")),
    )

    class Meta:
        model = WdmNode
        fields = ("device", "node_type", "grid", "description", "tags")


class WdmNodeFilterForm(NetBoxModelFilterSetForm):
    model = WdmNode
    node_type = forms.MultipleChoiceField(choices=WdmNodeTypeChoices, required=False)
    grid = forms.MultipleChoiceField(choices=WdmGridChoices, required=False)

    fieldsets = (
        FieldSet("q", "filter_id", "tag"),
        FieldSet("node_type", "grid", name=_("Attributes")),
    )


class WdmNodeImportForm(NetBoxModelImportForm):
    device = DynamicModelChoiceField(queryset=Device.objects.all())
    node_type = forms.ChoiceField(choices=WdmNodeTypeChoices)
    grid = forms.ChoiceField(choices=WdmGridChoices)

    class Meta:
        model = WdmNode
        fields = ("device", "node_type", "grid", "description")


# --- WdmLinePort ---


class WdmLinePortForm(_NodeScopedFormMixin, NetBoxModelForm):
    port_fields = ("rear_port",)

    wdm_node = DynamicModelChoiceField(queryset=WdmNode.objects.all(), label=_("WDM Node"))
    module = DynamicModelChoiceField(queryset=Module.objects.all(), required=False, label=_("Module"))
    rear_port = DynamicModelChoiceField(queryset=RearPort.objects.all(), label=_("Rear Port"))

    fieldsets = (
        FieldSet("wdm_node", "module", "rear_port", "direction", "role", name=_("Line Port")),
        FieldSet("tags", name=_("Additional")),
    )

    class Meta:
        model = WdmLinePort
        fields = ("wdm_node", "module", "rear_port", "direction", "role", "tags")

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        if self.instance.pk and self.instance.is_fixed:
            for field_name in WdmLinePort.FIXED_FIELDS:
                if field_name in self.fields:
                    self.fields[field_name].disabled = True


# --- WdmChannel ---


class WdmChannelForm(_NodeScopedFormMixin, NetBoxModelForm):
    port_fields = ("mux_front_port", "demux_front_port")

    wdm_node = DynamicModelChoiceField(queryset=WdmNode.objects.all(), label=_("WDM Node"))
    module = DynamicModelChoiceField(queryset=Module.objects.all(), required=False, label=_("Module"))
    mux_front_port = DynamicModelChoiceField(
        queryset=FrontPort.objects.all(), required=False, label=_("MUX Front Port")
    )
    demux_front_port = DynamicModelChoiceField(
        queryset=FrontPort.objects.all(), required=False, label=_("DEMUX Front Port")
    )

    fieldsets = (
        FieldSet(
            "wdm_node",
            "module",
            "mux_front_port",
            "demux_front_port",
            "status",
            name=_("Channel"),
        ),
        FieldSet("tags", name=_("Additional")),
    )

    class Meta:
        model = WdmChannel
        fields = (
            "wdm_node",
            "module",
            "mux_front_port",
            "demux_front_port",
            "status",
            "tags",
        )

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        if self.instance.pk and self.instance.is_fixed:
            for field_name in ("mux_front_port", "demux_front_port"):
                if field_name in self.fields:
                    self.fields[field_name].disabled = True


class WdmChannelBulkEditForm(NetBoxModelBulkEditForm):
    model = WdmChannel
    status = forms.ChoiceField(choices=WdmChannelStatusChoices, required=False)
    fieldsets = (FieldSet("status"),)
    nullable_fields = ()


class WdmChannelFilterForm(NetBoxModelFilterSetForm):
    model = WdmChannel
    status = forms.MultipleChoiceField(choices=WdmChannelStatusChoices, required=False)
    wdm_node_id = DynamicModelMultipleChoiceField(queryset=WdmNode.objects.all(), required=False, label=_("WDM Node"))

    fieldsets = (
        FieldSet("q", "filter_id", "tag"),
        FieldSet("wdm_node_id", "status", name=_("Attributes")),
    )


# --- WdmCircuit ---


class WdmCircuitForm(NetBoxModelForm):
    wavelength_paths = DynamicModelMultipleChoiceField(
        queryset=WdmWavelengthPath.objects.all(), required=False, label=_("Wavelength Paths")
    )
    tenant = DynamicModelChoiceField(queryset=Tenant.objects.all(), required=False)
    comments = CommentField()

    fieldsets = (
        FieldSet("name", "status", "wavelength_paths", "tenant", name=_("Circuit")),
        FieldSet("description", "comments", "tags", name=_("Additional")),
    )

    class Meta:
        model = WdmCircuit
        fields = ("name", "status", "wavelength_paths", "tenant", "description", "comments", "tags")


class WdmCircuitFilterForm(NetBoxModelFilterSetForm):
    model = WdmCircuit
    status = forms.MultipleChoiceField(choices=WdmCircuitStatusChoices, required=False)
    tenant_id = DynamicModelMultipleChoiceField(queryset=Tenant.objects.all(), required=False, label=_("Tenant"))

    fieldsets = (
        FieldSet("q", "filter_id", "tag"),
        FieldSet("status", "tenant_id", name=_("Attributes")),
    )


class WdmCircuitImportForm(NetBoxModelImportForm):
    status = forms.ChoiceField(choices=WdmCircuitStatusChoices)

    class Meta:
        model = WdmCircuit
        fields = ("name", "status", "description", "comments")
