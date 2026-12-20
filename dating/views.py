import mimetypes

from django.db import DatabaseError, transaction
from django.db.models import Exists, OuterRef, Q, Subquery
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from django.utils.cache import add_never_cache_headers
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import generics, serializers, status, viewsets
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from .access import VISIBLE_PROFILE, current_profile, locked_pair, matched_profiles, profile_data, require_match
from .models import Invitation, Photo, Profile, ProfileView, Reaction
from .serializers import (
    ContactSerializer,
    DiscoverFilterSerializer,
    EmailTokenSerializer,
    InvitationDecisionSerializer,
    InvitationInputSerializer,
    InvitationSerializer,
    OwnerProfileSerializer,
    PhotoSerializer,
    PhotoUploadSerializer,
    PublicProfileSerializer,
    ReactionInputSerializer,
    ReactionResultSerializer,
    RegisterSerializer,
)


class LoginView(TokenObtainPairView):
    serializer_class = EmailTokenSerializer
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "token"


class RefreshView(TokenRefreshView):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "token"


class RegisterView(generics.GenericAPIView):
    serializer_class = RegisterSerializer
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "register"

    @extend_schema(responses={201: OwnerProfileSerializer})
    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        profile = profile_data().get(pk=serializer.save().pk)
        return Response(OwnerProfileSerializer(profile, context=self.get_serializer_context()).data,
                        status=status.HTTP_201_CREATED)


class OwnerProfileView(generics.RetrieveUpdateAPIView):
    serializer_class = OwnerProfileSerializer
    http_method_names = ["get", "patch", "head", "options"]

    def get_object(self):
        return get_object_or_404(profile_data(), user=self.request.user)

    @transaction.atomic
    def patch(self, request, *args, **kwargs):
        get_object_or_404(Profile.objects.select_for_update(), user=request.user)
        return super().patch(request, *args, **kwargs)


class ProfileDetailView(generics.RetrieveAPIView):
    serializer_class = PublicProfileSerializer

    def get_object(self):
        viewer = current_profile(self.request)
        profile = get_object_or_404(profile_data().filter(VISIBLE_PROFILE).exclude(pk=viewer.pk),
                                    pk=self.kwargs["pk"])
        ProfileView.objects.update_or_create(viewer=viewer, target=profile)
        return profile


class DiscoverView(generics.GenericAPIView):
    serializer_class = PublicProfileSerializer

    @extend_schema(parameters=[DiscoverFilterSerializer], responses={200: PublicProfileSerializer})
    def get(self, request):
        viewer = current_profile(request)
        params = DiscoverFilterSerializer(data=request.query_params)
        params.is_valid(raise_exception=True)
        field_filters = {
            "gender": "gender",
            "min_age": "age__gte",
            "max_age": "age__lte",
            "city": "city__iexact",
            "status": "status",
        }
        filters = {field_filters[key]: value for key, value in params.validated_data.items()}
        reacted = Reaction.objects.filter(actor=viewer, target_id=OuterRef("pk"))
        candidates = Profile.objects.filter(VISIBLE_PROFILE, **filters).exclude(pk=viewer.pk)
        candidate_id = candidates.filter(~Exists(reacted)).order_by("?").values_list("pk", flat=True).first()
        if candidate_id is None:
            raise NotFound("Нет подходящих профилей без реакции.")
        profile = get_object_or_404(profile_data().filter(VISIBLE_PROFILE), pk=candidate_id)
        ProfileView.objects.update_or_create(viewer=viewer, target=profile)
        return Response(self.get_serializer(profile).data)


class PhotoListView(generics.GenericAPIView):
    serializer_class = PhotoSerializer
    parser_classes = [MultiPartParser]

    @extend_schema(responses=PhotoSerializer(many=True))
    def get(self, request):
        photos = current_profile(request).photos.all()
        return Response(self.get_serializer(photos, many=True).data)

    @extend_schema(request=PhotoUploadSerializer, responses={201: PhotoSerializer})
    @transaction.atomic
    def post(self, request):
        profile = get_object_or_404(Profile.objects.select_for_update(), user=request.user)
        upload = PhotoUploadSerializer(data=request.data)
        upload.is_valid(raise_exception=True)
        photo = Photo(profile=profile, image=upload.validated_data["image"],
                      is_primary=not profile.photos.exists())
        original_name = photo.image.name
        try:
            photo.save()
        except DatabaseError:
            if photo.image.name != original_name:
                photo.image.delete(save=False)
            raise
        return Response(self.get_serializer(photo).data, status=status.HTTP_201_CREATED)


class PhotoDeleteView(generics.DestroyAPIView):
    queryset = Photo.objects.all()
    serializer_class = PhotoSerializer

    @transaction.atomic
    def delete(self, request, *args, **kwargs):
        profile = get_object_or_404(Profile.objects.select_for_update(), user=request.user)
        photo = get_object_or_404(profile.photos, pk=kwargs["pk"])
        was_primary = photo.is_primary
        photo.delete()
        if was_primary:
            replacement = profile.photos.first()
            if replacement:
                profile.photos.filter(pk=replacement.pk).update(is_primary=True)
        return Response(status=status.HTTP_204_NO_CONTENT)


class PrimaryPhotoView(generics.GenericAPIView):
    queryset = Photo.objects.all()
    serializer_class = PhotoSerializer

    @extend_schema(request=None, responses={200: PhotoSerializer})
    @transaction.atomic
    def put(self, request, pk):
        profile = get_object_or_404(Profile.objects.select_for_update(), user=request.user)
        photo = get_object_or_404(profile.photos, pk=pk)
        if not photo.is_primary:
            profile.photos.filter(is_primary=True).update(is_primary=False)
            photo.is_primary = True
            photo.save(update_fields=["is_primary"])
        return Response(self.get_serializer(photo).data)


class PhotoContentView(generics.GenericAPIView):
    queryset = Photo.objects.all()
    serializer_class = PhotoSerializer

    @extend_schema(responses={
        (200, "image/jpeg"): OpenApiTypes.BINARY,
        (200, "image/png"): OpenApiTypes.BINARY,
        (200, "image/webp"): OpenApiTypes.BINARY,
    })
    def get(self, request, pk):
        photo = get_object_or_404(
            Photo.objects.filter(
                Q(profile__user=request.user) | Q(profile__is_visible=True, profile__user__is_active=True)
            ),
            pk=pk,
        )
        try:
            content = photo.image.open("rb")
        except FileNotFoundError as exc:
            raise NotFound("Файл фотографии отсутствует.") from exc
        response = FileResponse(content, content_type=mimetypes.guess_type(photo.image.name)[0])
        response["X-Content-Type-Options"] = "nosniff"
        add_never_cache_headers(response)
        return response


class ReactionView(generics.GenericAPIView):
    queryset = Profile.objects.all()
    serializer_class = ReactionInputSerializer

    @extend_schema(responses={200: ReactionResultSerializer})
    @transaction.atomic
    def put(self, request, pk):
        actor, target = locked_pair(current_profile(request), pk)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        reaction, _ = Reaction.objects.update_or_create(
            actor=actor, target=target, defaults=serializer.validated_data,
        )
        is_matched = actor.is_visible and matched_profiles(actor.pk).filter(pk=target.pk).exists()
        return Response({"target_id": target.pk, "kind": reaction.kind, "matched": is_matched})


class HistoryProfileSerializer(PublicProfileSerializer):
    event_at = serializers.DateTimeField(read_only=True)

    class Meta(PublicProfileSerializer.Meta):
        fields = (*PublicProfileSerializer.Meta.fields, "event_at")


class ProfileHistoryView(generics.ListAPIView):
    queryset = Profile.objects.none()
    serializer_class = HistoryProfileSerializer
    history_type = None

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return self.queryset
        actor = current_profile(self.request)
        reactions = Reaction.objects.filter(actor=actor, target_id=OuterRef("pk"))
        if self.history_type == "viewed":
            event = ProfileView.objects.filter(viewer=actor, target_id=OuterRef("pk")).values("viewed_at")
        elif self.history_type == "received":
            event = Reaction.objects.filter(
                actor_id=OuterRef("pk"), target=actor, kind=Reaction.Kind.LIKE
            ).values("updated_at")
        else:
            event = reactions.filter(kind=self.history_type).values("updated_at")
        return profile_data().filter(VISIBLE_PROFILE).annotate(
            event_at=Subquery(event[:1]),
        ).filter(event_at__isnull=False).order_by("-event_at", "pk")


class MatchesView(generics.ListAPIView):
    queryset = Profile.objects.none()
    serializer_class = PublicProfileSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return self.queryset
        actor = current_profile(self.request)
        if not actor.is_visible:
            return self.queryset.order_by("pk")
        return profile_data().filter(pk__in=matched_profiles(actor.pk).values("pk")).order_by("pk")


class ContactView(generics.GenericAPIView):
    queryset = Profile.objects.all()
    serializer_class = ContactSerializer

    @transaction.atomic
    def get(self, request, pk):
        actor, target = locked_pair(current_profile(request), pk)
        require_match(actor, target)
        if not (actor.share_contact and actor.contact and target.share_contact and target.contact):
            raise PermissionDenied("Оба пользователя должны указать контакт и разрешить обмен.")
        response = Response({"profile_id": target.pk, "contact": target.contact})
        add_never_cache_headers(response)
        return response


@extend_schema_view(
    create=extend_schema(request=InvitationInputSerializer, responses={201: InvitationSerializer}),
    partial_update=extend_schema(request=InvitationDecisionSerializer, responses={200: InvitationSerializer}),
)
class InvitationViewSet(viewsets.GenericViewSet):
    queryset = Invitation.objects.none()
    serializer_class = InvitationSerializer
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return self.queryset
        actor = current_profile(self.request)
        if not actor.is_visible:
            return self.queryset
        matches = matched_profiles(actor.pk).values("pk")
        return Invitation.objects.filter(
            Q(sender=actor, recipient_id__in=matches) | Q(recipient=actor, sender_id__in=matches),
        )

    def list(self, request):
        page = self.paginate_queryset(self.get_queryset())
        return self.get_paginated_response(self.get_serializer(page, many=True).data)

    def retrieve(self, request, pk=None):
        return Response(self.get_serializer(self.get_object()).data)

    @transaction.atomic
    def create(self, request):
        serializer = InvitationInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        actor, recipient = locked_pair(current_profile(request), serializer.validated_data["recipient_id"])
        require_match(actor, recipient)
        pair = [actor.pk, recipient.pk]
        if Invitation.objects.filter(
            sender_id__in=pair, recipient_id__in=pair, status=Invitation.Status.PENDING,
        ).exists():
            raise ValidationError({"recipient_id": "Между вами уже есть приглашение без ответа."})
        invitation = Invitation.objects.create(
            sender=actor, recipient=recipient, message=serializer.validated_data["message"],
        )
        return Response(self.get_serializer(invitation).data, status=status.HTTP_201_CREATED)

    @transaction.atomic
    def partial_update(self, request, pk=None):
        invitation = self.get_object()
        actor = current_profile(request)
        if invitation.recipient_id != actor.pk:
            raise PermissionDenied("Ответить может только получатель.")
        actor, sender = locked_pair(actor, invitation.sender_id)
        require_match(actor, sender)
        invitation = Invitation.objects.select_for_update().get(pk=invitation.pk)
        if invitation.status != Invitation.Status.PENDING:
            raise ValidationError({"status": "На приглашение уже ответили."})
        serializer = InvitationDecisionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        invitation.status = serializer.validated_data["status"]
        invitation.save(update_fields=["status"])
        return Response(self.get_serializer(invitation).data)
