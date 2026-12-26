"""The WDM menu and the list pages it opens."""

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from netbox_wdm.navigation import menu


def test_wavelength_path_menu_item_names_the_page_it_opens():
    """Regression for issue 85: the item labelled "Channels" opened the wavelength path list."""
    items = {item.link: item for group in menu.groups for item in group.items}
    item = items["plugins:netbox_wdm:wdmwavelengthpath_list"]

    assert str(item.link_text) == "Wavelength Paths"
    assert list(item.permissions) == ["netbox_wdm.view_wdmwavelengthpath"]


@pytest.mark.django_db
def test_wavelength_path_list_has_no_buttons_without_a_destination(client):
    """Regression for issue 85: paths are discovered by tracing, so there is nothing to add or import."""
    client.force_login(get_user_model().objects.create_superuser("navadmin"))

    response = client.get(reverse("plugins:netbox_wdm:wdmwavelengthpath_list"))

    assert response.status_code == 200
    assert 'href="None' not in response.content.decode()
    assert 'formaction="None' not in response.content.decode()
