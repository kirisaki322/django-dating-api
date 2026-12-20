from django.db.models import Count, Exists, OuterRef, Q
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import NotFound, PermissionDenied

from .models import Profile, Reaction


VISIBLE_PROFILE = Q(is_visible=True, user__is_active=True)


def profile_data():
    return Profile.objects.select_related("user").prefetch_related("photos").annotate(
        likes_count=Count(
            "reactions_received",
            filter=Q(
                reactions_received__kind=Reaction.Kind.LIKE,
                reactions_received__actor__is_visible=True,
                reactions_received__actor__user__is_active=True,
            ),
        ),
    )


def current_profile(request):
    return get_object_or_404(Profile, user=request.user)


def locked_pair(actor, target_id):
    """Call inside a transaction before mutating a relationship between two profiles."""
    if target_id == actor.id:
        raise NotFound()
    profiles = {
        profile.id: profile
        for profile in Profile.objects.select_for_update().filter(
            pk__in=[actor.id, target_id],
        ).order_by("pk")
    }
    target = profiles.get(target_id)
    if target is None or not target.is_visible or not target.user.is_active:
        raise NotFound()
    return profiles[actor.id], target


def matched_profiles(actor_id):
    given = Reaction.objects.filter(actor_id=actor_id, target_id=OuterRef("pk"), kind=Reaction.Kind.LIKE)
    received = Reaction.objects.filter(target_id=actor_id, actor_id=OuterRef("pk"), kind=Reaction.Kind.LIKE)
    return Profile.objects.filter(VISIBLE_PROFILE).filter(Exists(given), Exists(received))


def require_match(actor, target):
    if not actor.is_visible or not matched_profiles(actor.id).filter(pk=target.id).exists():
        raise PermissionDenied("Действие доступно только при взаимном лайке открытых профилей.")
