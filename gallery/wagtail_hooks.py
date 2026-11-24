"""Native Wagtail sidebar shortcuts for the existing protected gallery desks.

This is navigation only. Every destination still enforces server-side
authorization and the menu never exposes financial data to editorial users.
"""
from django.urls import reverse
from wagtail import hooks
from wagtail.admin.menu import Menu, MenuItem, SubmenuMenuItem


class ProtectedShortcut(MenuItem):
    def __init__(self, label, url_name, predicate, **kwargs):
        super().__init__(label, reverse(url_name), **kwargs)
        self._predicate = predicate

    def is_shown(self, request):
        return bool(request.user.is_authenticated and request.user.is_staff
                    and self._predicate(request.user))


def _catalogue(user):
    return user.is_superuser or user.has_perm("gallery.change_artwork")


def _editorial(user):
    from home.editorial_ops import can_access
    return can_access(user)


def _finance(user):
    return user.is_superuser or user.has_perm("gallery.change_order")


def _enquiries(user):
    return user.is_superuser or user.has_perm("gallery.change_enquiry")


@hooks.register("register_admin_menu_item")
def gallery_desks_menu():
    return SubmenuMenuItem(
        "Gallery operations",
        Menu(items=[
            ProtectedShortcut("Artwork content", "catalogue_quality", _catalogue,
                              icon_name="image", order=100),
            ProtectedShortcut("Journal & events", "editorial_desk", _editorial,
                              icon_name="doc-full", order=110),
            ProtectedShortcut("Collector enquiries", "enquiry_ops", _enquiries,
                              icon_name="mail", order=120),
            ProtectedShortcut("Orders & refunds", "finance_ops", _finance,
                              icon_name="doc-full-inverse", order=130),
            ProtectedShortcut("Launch readiness", "launch_readiness", _finance,
                              icon_name="tick-inverse", order=140),
        ]),
        icon_name="cog", order=850,
    )


@hooks.register("construct_homepage_panels")
def gallery_action_queue_home(request, panels):
    """Add an in-app action list only for users with relevant desk access."""
    from .staff_action_queue import GalleryActionQueuePanel, permitted_sections
    if permitted_sections(request.user):
        panels.append(GalleryActionQueuePanel(request.user))
