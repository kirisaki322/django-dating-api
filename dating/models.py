from uuid import uuid4

from django.conf import settings
from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.db import models


def photo_path(instance, filename):
    extension = filename.rpartition(".")[2].lower()
    return f"photos/{instance.profile_id}/{uuid4().hex}.{extension}"


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, email, password=None, **extra_fields):
        if not email:
            raise ValueError("Укажите email.")
        user = self.model(email=self.normalize_email(email).strip().lower(), **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        if not extra_fields["is_staff"] or not extra_fields["is_superuser"]:
            raise ValueError("Для суперпользователя нужны is_staff и is_superuser.")
        return self.create_user(email, password, **extra_fields)


class User(AbstractBaseUser, PermissionsMixin):
    email = models.EmailField(unique=True)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)

    objects = UserManager()
    USERNAME_FIELD = "email"


class Profile(models.Model):
    class Gender(models.TextChoices):
        FEMALE = "female", "Женский"
        MALE = "male", "Мужской"
        OTHER = "other", "Другой"

    class Status(models.TextChoices):
        LOOKING = "looking", "В поиске"
        BUSY = "busy", "Занят"
        UNSPECIFIED = "unspecified", "Без статуса"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    full_name = models.CharField(max_length=180)
    gender = models.CharField(max_length=12, choices=Gender.choices)
    age = models.PositiveSmallIntegerField()
    city = models.CharField(max_length=120)
    interests = models.TextField(blank=True, max_length=2000)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.LOOKING)
    is_visible = models.BooleanField(default=True)
    contact = models.CharField(max_length=200, blank=True)
    share_contact = models.BooleanField(default=False)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(condition=models.Q(age__gte=18, age__lte=120), name="profile_valid_age"),
        ]


class Photo(models.Model):
    profile = models.ForeignKey(Profile, related_name="photos", on_delete=models.CASCADE)
    image = models.ImageField(upload_to=photo_path)
    is_primary = models.BooleanField(default=False)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                fields=["profile"], condition=models.Q(is_primary=True), name="one_primary_photo"
            ),
        ]


class Reaction(models.Model):
    class Kind(models.TextChoices):
        LIKE = "like", "Лайк"
        DISLIKE = "dislike", "Дизлайк"

    actor = models.ForeignKey(Profile, related_name="reactions_given", on_delete=models.CASCADE)
    target = models.ForeignKey(Profile, related_name="reactions_received", on_delete=models.CASCADE)
    kind = models.CharField(max_length=8, choices=Kind.choices)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["actor", "target"], name="unique_profile_reaction"),
            models.CheckConstraint(condition=~models.Q(actor=models.F("target")), name="reaction_not_self"),
        ]


class ProfileView(models.Model):
    viewer = models.ForeignKey(Profile, related_name="profile_views", on_delete=models.CASCADE)
    target = models.ForeignKey(Profile, on_delete=models.CASCADE)
    viewed_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-viewed_at", "-id"]
        constraints = [models.UniqueConstraint(fields=["viewer", "target"], name="unique_profile_view")]


class Invitation(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Ожидает ответа"
        ACCEPTED = "accepted", "Принято"
        DECLINED = "declined", "Отклонено"

    sender = models.ForeignKey(Profile, related_name="invitations_sent", on_delete=models.CASCADE)
    recipient = models.ForeignKey(Profile, related_name="invitations_received", on_delete=models.CASCADE)
    message = models.CharField(max_length=500)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["sender", "recipient"], condition=models.Q(status="pending"),
                name="one_pending_invitation_per_direction",
            ),
            models.CheckConstraint(
                condition=~models.Q(sender=models.F("recipient")), name="invitation_not_self"
            ),
        ]
