"""Impact endpoints: which wavelength paths and circuits a node or module failure takes down (issue #70)."""

import pytest
from dcim.models import Module, ModuleBay, ModuleType
from django.contrib.contenttypes.models import ContentType
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient
from users.models import ObjectPermission, User

from netbox_wdm.choices import WdmNodeTypeChoices
from netbox_wdm.models import WdmCircuit, WdmNode, WdmWavelengthPath
from netbox_wdm.testing import create_cwdm_cassette_module_type, modular_chassis_span
from netbox_wdm.trace import rebuild_wavelength_paths_for_node

pytestmark = pytest.mark.django_db

NODE_URL = "/api/plugins/wdm/wdm-nodes/{}/impact/"
MODULE_URL = "/api/plugins/wdm/modules/{}/impact/"


def _paths_between(*nodes):
    """IDs of the wavelength paths that have a channel on every given node."""
    paths = WdmWavelengthPath.objects.all()
    for node in nodes:
        paths = paths.filter(path_channels__channel__wdm_node=node)
    return set(paths.values_list("pk", flat=True))


def _ids(rows):
    return {row["id"] for row in rows}


@pytest.fixture
def span(wdm_site, wdm_manufacturer, dt_pp, wdm_roles):
    """A hub chassis with two cassettes, each lit to its own peer, and one circuit per span."""
    topo = modular_chassis_span(wdm_site, create_cwdm_cassette_module_type(wdm_manufacturer), dt_pp, wdm_roles)
    nodes = {name: bundle.node for name, bundle in topo.bundles.items()}
    for node in nodes.values():
        rebuild_wavelength_paths_for_node(node)
    for peer in ("peer1", "peer2"):
        paths = _paths_between(nodes["hub"], nodes[peer])
        assert len(paths) >= 2
        nodes[f"{peer}_circuit"] = WdmCircuit.objects.create(name=f"CIRCUIT-{peer}")
        nodes[f"{peer}_circuit"].wavelength_paths.set(paths)
    return nodes


@pytest.fixture
def client_with():
    """Build an API client whose user can view the given models, optionally constrained."""

    def make(**constraints_by_model):
        user = User.objects.create_user(username="oncall", password="password")
        for label, constraints in constraints_by_model.items():
            app_label, model = label.split("__")
            permission = ObjectPermission.objects.create(name=label, actions=["view"], constraints=constraints)
            permission.object_types.add(ContentType.objects.get(app_label=app_label, model=model))
            permission.users.add(user)
        client = APIClient()
        client.force_login(user)
        return client

    return make


@pytest.fixture
def client():
    api = APIClient()
    api.force_login(User.objects.create_superuser(username="impact_admin", password="password"))
    return api


def test_node_impact_covers_every_module(client, span):
    data = client.get(NODE_URL.format(span["hub"].pk)).data

    assert data["has_channels"] is True
    assert _ids(data["wavelength_paths"]) == _paths_between(span["hub"])
    assert _ids(data["circuits"]) == {span["peer1_circuit"].pk, span["peer2_circuit"].pk}


def test_module_impact_excludes_the_other_module(client, span):
    module = Module.objects.get(device=span["hub"].device, module_bay__name="MUX1")

    data = client.get(MODULE_URL.format(module.pk)).data

    assert data["has_channels"] is True
    assert _ids(data["wavelength_paths"]) == _paths_between(span["hub"], span["peer1"])
    assert _ids(data["circuits"]) == {span["peer1_circuit"].pk}


def test_module_impact_includes_modules_installed_inside_it(client, span):
    """A failed carrier card takes down the cassettes plugged into it."""
    device = span["hub"].device
    cassette = Module.objects.get(device=device, module_bay__name="MUX1")
    carrier_type = ModuleType.objects.create(manufacturer=cassette.module_type.manufacturer, model="CARRIER")
    slot = ModuleBay.objects.create(device=device, name="SLOT")
    carrier = Module.objects.create(device=device, module_bay=slot, module_type=carrier_type)
    ModuleBay.objects.filter(pk=cassette.module_bay_id).update(module=carrier)
    cassette.module_bay.refresh_from_db()
    cassette.module_bay.save()

    data = client.get(MODULE_URL.format(carrier.pk)).data

    assert _ids(data["wavelength_paths"]) == _paths_between(span["hub"], span["peer1"])


def test_node_without_channels_is_flagged(client, span):
    """An amplifier owns no channels, so an empty answer must not read as "nothing affected"."""
    pp = span["hub"].device.site.devices.filter(wdm_node__isnull=True).first()
    amplifier = WdmNode.objects.create(device=pp, node_type=WdmNodeTypeChoices.AMPLIFIER)

    data = client.get(NODE_URL.format(amplifier.pk)).data

    assert data == {"has_channels": False, "wavelength_paths": [], "circuits": []}


def test_impact_hides_objects_the_user_cannot_view(client_with, span):
    visible_path = min(_paths_between(span["hub"], span["peer1"]))
    client = client_with(
        netbox_wdm__wdmnode=None,
        netbox_wdm__wdmwavelengthpath={"pk": visible_path},
        netbox_wdm__wdmcircuit={"name": "CIRCUIT-peer1"},
    )

    data = client.get(NODE_URL.format(span["hub"].pk)).data

    assert _ids(data["wavelength_paths"]) == {visible_path}
    assert _ids(data["circuits"]) == {span["peer1_circuit"].pk}
    assert data["circuits"][0]["wavelength_paths"] == [visible_path]


def test_module_impact_requires_view_on_the_module(client_with, span):
    modules = Module.objects.filter(device=span["hub"].device)
    allowed, denied = modules.get(module_bay__name="MUX1"), modules.get(module_bay__name="MUX2")
    client = client_with(dcim__module={"pk": allowed.pk})

    assert client.get(MODULE_URL.format(allowed.pk)).status_code == 200
    assert client.get(MODULE_URL.format(denied.pk)).status_code == 404


def test_query_count_does_not_grow_with_the_blast_radius(client, span):
    """The hub carries twice the paths and circuits of a peer for the same number of queries."""
    client.get(NODE_URL.format(span["peer1"].pk))  # warm content type and config caches

    counts = {}
    for name in ("peer1", "hub"):
        with CaptureQueriesContext(connection) as ctx:
            assert client.get(NODE_URL.format(span[name].pk)).status_code == 200
        counts[name] = len(ctx.captured_queries)

    assert counts["hub"] == counts["peer1"]
