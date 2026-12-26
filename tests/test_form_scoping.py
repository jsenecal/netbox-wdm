"""Port and port template dropdowns are scoped to the node, module and profile (issue 74)."""

import json

import pytest
from dcim.filtersets import (
    FrontPortFilterSet,
    FrontPortTemplateFilterSet,
    ModuleFilterSet,
    RearPortFilterSet,
    RearPortTemplateFilterSet,
)
from dcim.models import (
    Device,
    DeviceType,
    FrontPort,
    FrontPortTemplate,
    Manufacturer,
    Module,
    ModuleBay,
    ModuleType,
    RearPort,
    RearPortTemplate,
    Site,
)
from django.core.exceptions import ValidationError

from netbox_wdm.choices import WdmGridChoices, WdmLineDirectionChoices, WdmNodeTypeChoices
from netbox_wdm.forms import WdmChannelForm, WdmChannelPlanForm, WdmLinePortForm, WdmLinePortPlanForm
from netbox_wdm.models import WdmChannel, WdmLinePort, WdmLinePortPlan, WdmNode, WdmProfile

pytestmark = pytest.mark.django_db


def make_chassis(name, device_type, site, role, module_type):
    """A node with one fixed front/rear port and one of each in a cassette, named alike on every chassis."""
    device = Device.objects.create(name=name, site=site, device_type=device_type, role=role)
    bay = ModuleBay.objects.create(device=device, name="Bay 1", position="1")
    module = Module.objects.create(device=device, module_bay=bay, module_type=module_type)
    ports = {
        "node": WdmNode.objects.create(device=device, node_type=WdmNodeTypeChoices.ROADM, grid=WdmGridChoices.CWDM),
        "module": module,
        "front": FrontPort.objects.create(device=device, name="CH1", type="lc"),
        "rear": RearPort.objects.create(device=device, name="COM", type="lc"),
        "module_front": FrontPort.objects.create(device=device, module=module, name="M-CH1", type="lc"),
        "module_rear": RearPort.objects.create(device=device, module=module, name="M-COM", type="lc"),
    }
    return ports


@pytest.fixture
def anchors():
    manufacturer = Manufacturer.objects.create(name="Scope Mfg", slug="scope-mfg")
    return (
        DeviceType.objects.create(manufacturer=manufacturer, model="Scope Chassis", slug="scope-chassis"),
        ModuleType.objects.create(manufacturer=manufacturer, model="Scope Cassette"),
    )


@pytest.fixture
def chassis_pair(anchors, wdm_roles):
    site = Site.objects.create(name="Scope Site", slug="scope-site")
    device_type, module_type = anchors
    return [make_chassis(n, device_type, site, wdm_roles["wdm-mux"], module_type) for n in ("a", "b")]


def offered(form, field_name, filterset):
    """What the browser is offered: the widget's static query parameters run through the API filterset."""
    widget = form.fields[field_name].widget
    params = {p["queryParam"]: p["queryValue"] for p in json.loads(widget.attrs.get("data-static-params", "[]"))}
    assert params, f"{field_name} is not scoped"
    result = filterset(params, filterset.Meta.model.objects.all())
    assert result.is_valid(), result.errors
    accepted = set(form.fields[field_name].queryset)
    assert set(result.qs) == accepted, "dropdown and form validation disagree"
    return accepted


class TestNodeScopedForms:
    def test_channel_ports_follow_node_and_module(self, chassis_pair):
        mine = chassis_pair[0]
        form = WdmChannelForm(initial={"wdm_node": str(mine["node"].pk), "module": str(mine["module"].pk)})

        assert offered(form, "module", ModuleFilterSet) == {mine["module"]}
        assert offered(form, "mux_front_port", FrontPortFilterSet) == {mine["module_front"]}
        assert offered(form, "demux_front_port", FrontPortFilterSet) == {mine["module_front"]}

    def test_channel_ports_without_module_exclude_module_ports(self, chassis_pair):
        mine = chassis_pair[0]
        form = WdmChannelForm(data={"wdm_node": mine["node"].pk, "module": ""})

        assert offered(form, "mux_front_port", FrontPortFilterSet) == {mine["front"]}

    def test_module_of_another_node_is_ignored(self, chassis_pair):
        mine, other = chassis_pair
        form = WdmChannelForm(initial={"wdm_node": mine["node"].pk, "module": other["module"].pk})

        assert offered(form, "mux_front_port", FrontPortFilterSet) == {mine["front"]}

    def test_line_port_rear_port_on_edit(self, chassis_pair):
        mine = chassis_pair[0]
        line_port = WdmLinePort.objects.create(
            wdm_node=mine["node"], rear_port=mine["rear"], direction=WdmLineDirectionChoices.COMMON
        )

        form = WdmLinePortForm(instance=line_port)

        assert offered(form, "rear_port", RearPortFilterSet) == {mine["rear"]}

    def test_plan_forms_without_a_profile_still_reload_on_change(self):
        for form in (WdmChannelPlanForm(), WdmLinePortPlanForm()):
            assert form.fields["profile"].widget.attrs["hx-target"] == "#form_fields"

    def test_changing_node_or_module_reloads_the_form(self):
        for form in (WdmChannelForm(), WdmLinePortForm()):
            for name in ("wdm_node", "module"):
                assert form.fields[name].widget.attrs["hx-target"] == "#form_fields"


class TestProfileScopedForms:
    @pytest.mark.parametrize("anchor_field", ["device_type", "module_type"])
    def test_templates_follow_profile_anchor(self, anchors, anchor_field):
        device_type, module_type = anchors
        anchor = {"device_type": device_type, "module_type": module_type}[anchor_field]
        other = ModuleType.objects.create(manufacturer=module_type.manufacturer, model="Other Cassette")
        front = FrontPortTemplate.objects.create(name="CH1", type="lc", **{anchor_field: anchor})
        rear = RearPortTemplate.objects.create(name="COM", type="lc", **{anchor_field: anchor})
        FrontPortTemplate.objects.create(name="CH1", type="lc", module_type=other)
        RearPortTemplate.objects.create(name="COM", type="lc", module_type=other)
        profile = WdmProfile.objects.create(
            node_type=WdmNodeTypeChoices.TERMINAL_MUX, grid=WdmGridChoices.CWDM, **{anchor_field: anchor}
        )

        channel_form = WdmChannelPlanForm(initial={"profile": profile.pk})
        line_form = WdmLinePortPlanForm(instance=WdmLinePortPlan(profile=profile, rear_port_template=rear))

        assert offered(channel_form, "mux_front_port_template", FrontPortTemplateFilterSet) == {front}
        assert offered(channel_form, "demux_front_port_template", FrontPortTemplateFilterSet) == {front}
        assert offered(line_form, "rear_port_template", RearPortTemplateFilterSet) == {rear}


class TestPortsBelongToNodeDevice:
    """The model rejects what the dropdowns no longer offer."""

    def test_line_port_rear_port_of_another_device(self, chassis_pair):
        mine, other = chassis_pair
        line_port = WdmLinePort(
            wdm_node=mine["node"], rear_port=other["rear"], direction=WdmLineDirectionChoices.COMMON
        )

        with pytest.raises(ValidationError) as exc:
            line_port.full_clean()
        assert "rear_port" in exc.value.message_dict

    def test_channel_front_port_of_another_device(self, chassis_pair):
        mine, other = chassis_pair
        channel = WdmChannel(wdm_node=mine["node"], grid_position=1, demux_front_port=other["front"])

        with pytest.raises(ValidationError) as exc:
            channel.full_clean()
        assert "demux_front_port" in exc.value.message_dict

    def test_apply_mapping_front_port_of_another_device(self, chassis_pair):
        mine, other = chassis_pair
        channel = WdmChannel.objects.create(wdm_node=mine["node"], grid_position=1)

        errors = mine["node"].validate_channel_mapping({channel.pk: {"mux": other["front"].pk, "demux": None}})

        assert len(errors) == 1
