from pathlib import Path

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as PasswordValidationError
from django.db import IntegrityError, transaction
from django.urls import reverse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from .models import Invitation, Photo, Profile, Reaction, User


PROFILE_FIELDS = ("full_name", "gender", "age", "city", "interests", "status")


class ProfileFieldsSerializer(serializers.ModelSerializer):
    age = serializers.IntegerField(min_value=18, max_value=120)

    class Meta:
        model = Profile
        fields = PROFILE_FIELDS


class RegisterSerializer(ProfileFieldsSerializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, max_length=128, trim_whitespace=False)

    class Meta(ProfileFieldsSerializer.Meta):
        fields = ProfileFieldsSerializer.Meta.fields + ("email", "password")

    def validate(self, attrs):
        attrs["email"] = attrs["email"].lower()
        if User.objects.filter(email=attrs["email"]).exists():
            raise serializers.ValidationError({"email": "Этот email уже зарегистрирован."})
        try:
            validate_password(attrs["password"], User(email=attrs["email"]))
        except PasswordValidationError as exc:
            raise serializers.ValidationError({"password": exc.messages}) from exc
        return attrs

    def create(self, validated_data):
        email = validated_data.pop("email")
        password = validated_data.pop("password")
        try:
            with transaction.atomic():
                user = User.objects.create_user(email=email, password=password)
                return Profile.objects.create(user=user, **validated_data)
        except IntegrityError:
            if User.objects.filter(email=email).exists():
                raise serializers.ValidationError({"email": "Этот email уже зарегистрирован."}) from None
            raise


class EmailTokenSerializer(TokenObtainPairSerializer):
    def validate(self, attrs):
        attrs["email"] = attrs["email"].strip().lower()
        return super().validate(attrs)


class PhotoSerializer(serializers.ModelSerializer):
    url = serializers.SerializerMethodField()

    class Meta:
        model = Photo
        fields = ("id", "url", "is_primary")
        read_only_fields = fields

    @extend_schema_field(OpenApiTypes.URI)
    def get_url(self, photo):
        path = reverse("photo-content", kwargs={"pk": photo.pk})
        return self.context["request"].build_absolute_uri(path)


class PhotoUploadSerializer(serializers.Serializer):
    image = serializers.ImageField()

    def validate_image(self, image):
        if image.size > 5 * 1024 * 1024:
            raise serializers.ValidationError("Размер файла не должен превышать 5 МБ.")
        formats = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}
        decoded = image.image
        if decoded.format not in formats or getattr(decoded, "is_animated", False):
            raise serializers.ValidationError("Загрузите статическое изображение JPEG, PNG или WebP.")
        if decoded.width * decoded.height > 16_000_000:
            raise serializers.ValidationError("Разрешение не должно превышать 16 мегапикселей.")
        image.name = f"{Path(image.name).stem}.{formats[decoded.format]}"
        return image


class PublicProfileSerializer(ProfileFieldsSerializer):
    photos = PhotoSerializer(many=True, read_only=True)
    primary_photo = serializers.SerializerMethodField()
    likes_count = serializers.IntegerField(read_only=True)

    class Meta(ProfileFieldsSerializer.Meta):
        fields = ("id", *PROFILE_FIELDS, "photos", "primary_photo", "likes_count")
        read_only_fields = ("id",)

    @extend_schema_field(PhotoSerializer(allow_null=True))
    def get_primary_photo(self, profile):
        photo = next((entry for entry in profile.photos.all() if entry.is_primary), None)
        return PhotoSerializer(photo, context=self.context).data if photo else None


class OwnerProfileSerializer(PublicProfileSerializer):
    email = serializers.EmailField(source="user.email", read_only=True)

    class Meta(PublicProfileSerializer.Meta):
        fields = (*PublicProfileSerializer.Meta.fields, "email", "is_visible", "contact", "share_contact")

    def validate(self, attrs):
        contact = attrs.get("contact", getattr(self.instance, "contact", ""))
        if attrs.get("share_contact", getattr(self.instance, "share_contact", False)) and not contact:
            raise serializers.ValidationError({"contact": "Укажите контакт или отключите обмен контактами."})
        return attrs


class DiscoverFilterSerializer(serializers.Serializer):
    gender = serializers.ChoiceField(choices=Profile.Gender.choices, required=False)
    min_age = serializers.IntegerField(min_value=18, max_value=120, required=False)
    max_age = serializers.IntegerField(min_value=18, max_value=120, required=False)
    city = serializers.CharField(max_length=120, required=False)
    status = serializers.ChoiceField(choices=Profile.Status.choices, required=False)

    def validate(self, attrs):
        if attrs.get("min_age", 18) > attrs.get("max_age", 120):
            raise serializers.ValidationError({"max_age": "Максимальный возраст меньше минимального."})
        return attrs


class ReactionInputSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=Reaction.Kind.choices)


class ReactionResultSerializer(ReactionInputSerializer):
    target_id = serializers.IntegerField()
    matched = serializers.BooleanField()


class InvitationInputSerializer(serializers.Serializer):
    recipient_id = serializers.IntegerField(min_value=1)
    message = serializers.CharField(max_length=500)


class InvitationSerializer(serializers.ModelSerializer):
    sender_id = serializers.IntegerField(read_only=True)
    recipient_id = serializers.IntegerField(read_only=True)

    class Meta:
        model = Invitation
        fields = ("id", "sender_id", "recipient_id", "message", "status", "created_at")
        read_only_fields = fields


class InvitationDecisionSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=["accepted", "declined"])


class ContactSerializer(serializers.Serializer):
    profile_id = serializers.IntegerField()
    contact = serializers.CharField()
