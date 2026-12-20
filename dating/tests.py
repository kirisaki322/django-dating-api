from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from PIL import Image
from rest_framework.test import APITestCase

from .models import Invitation, Photo, Profile, Reaction

User = get_user_model()


def make_profile(email, **attrs):
    user = User.objects.create_user(email=email, password="a portable astronomy book!")
    return Profile.objects.create(
        user=user, **{
            "full_name": "Алекс Иванов", "gender": "other", "age": 28, "city": "Москва", **attrs,
        },
    )


class DatingAPITests(APITestCase):
    def setUp(self):
        self.alex = make_profile("alex@example.test")
        self.ana = make_profile("ana@example.test", full_name="Анна Иванова", gender="female", age=25)
        self.ivan = make_profile("ivan@example.test", gender="male", city="Казань")

    def sign_in(self, profile):
        self.client.force_authenticate(profile.user)

    def react(self, actor, target, kind="like"):
        self.sign_in(actor)
        return self.client.put(reverse("reaction", args=[target.pk]), {"kind": kind}, format="json")

    def create_match(self):
        self.assertEqual(self.react(self.alex, self.ana).status_code, 200)
        result = self.react(self.ana, self.alex)
        self.assertEqual(result.status_code, 200)
        self.assertTrue(result.data["matched"])

    def test_registration_login_and_token_refresh(self):
        data = {
            "email": "New@example.test", "password": "winter trees break gravity!",
            "full_name": "Тестовый Пользователь", "gender": "other", "age": 27, "city": "Москва",
        }
        registration = self.client.post(reverse("register"), data, format="json")
        self.assertEqual(registration.status_code, 201)
        self.assertEqual(registration.data["email"], "new@example.test")
        self.assertNotIn("password", registration.data)
        self.assertTrue(User.objects.get(email="new@example.test").check_password(data["password"]))
        self.assertEqual(self.client.post(reverse("register"), data, format="json").status_code, 400)
        self.assertEqual(self.client.get(reverse("me")).status_code, 401)

        login = self.client.post(reverse("token"), {"email": data["email"], "password": data["password"]})
        self.assertEqual(login.status_code, 200)
        refreshed = self.client.post(reverse("token-refresh"), {"refresh": login.data["refresh"]})
        self.assertEqual(refreshed.status_code, 200)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {refreshed.data['access']}")
        self.assertEqual(self.client.get(reverse("me")).data["full_name"], data["full_name"])

    def test_registration_validates_age_and_password(self):
        invalid = self.client.post(reverse("register"), {
            "email": "young@example.test", "password": "123", "full_name": "Тестовый Пользователь",
            "gender": "other", "age": 15, "city": "Москва",
        }, format="json")
        self.assertEqual(invalid.status_code, 400)
        self.assertIn("age", invalid.data)
        self.assertFalse(User.objects.filter(email="young@example.test").exists())
        weak = self.client.post(reverse("register"), {
            "email": "weak@example.test", "password": "123", "full_name": "Тестовый Пользователь",
            "gender": "other", "age": 21, "city": "Москва",
        }, format="json")
        self.assertEqual(weak.status_code, 400)
        self.assertIn("password", weak.data)

    def test_discovery_filters_and_logs_last_view(self):
        make_profile("older@example.test", gender="female", age=44)
        make_profile("hidden@example.test", gender="female", age=25, is_visible=False)
        make_profile("busy@example.test", gender="female", age=25, status="busy")
        self.sign_in(self.alex)
        filters = {"gender": "female", "min_age": 23, "max_age": 30, "city": "Москва", "status": "looking"}
        discovery = self.client.get(reverse("discover"), filters)
        self.assertEqual(discovery.status_code, 200)
        self.assertEqual(discovery.data["id"], self.ana.pk)
        self.assertNotIn("email", discovery.data)
        self.assertNotIn("contact", discovery.data)
        self.assertEqual(self.client.get(reverse("profile", args=[self.ana.pk])).status_code, 200)
        views = self.client.get(reverse("viewed"))
        self.assertEqual(views.data["count"], 1)
        self.assertIn("event_at", views.data["results"][0])
        self.assertEqual(self.client.get(reverse("discover"), {"min_age": 35, "max_age": 30}).status_code, 400)
        self.assertEqual(self.react(self.alex, self.ana, "dislike").status_code, 200)
        self.assertEqual(self.client.get(reverse("discover"), filters).status_code, 404)

    def test_reaction_histories_counts_and_mutual_likes(self):
        self.create_match()
        received = self.client.get(reverse("received"))
        self.assertEqual([item["id"] for item in received.data["results"]], [self.alex.pk])
        self.assertEqual(self.client.get(reverse("me")).data["likes_count"], 1)
        self.assertEqual(self.client.get(reverse("liked")).data["count"], 1)
        self.assertEqual(self.client.get(reverse("matches")).data["count"], 1)
        self.assertEqual(self.react(self.ana, self.ana).status_code, 404)

        changed = self.react(self.ana, self.alex, "dislike")
        self.assertFalse(changed.data["matched"])
        self.assertEqual(Reaction.objects.count(), 2)
        self.assertEqual(self.client.get(reverse("liked")).data["count"], 0)
        self.assertEqual(self.client.get(reverse("disliked")).data["count"], 1)
        self.assertEqual(self.client.get(reverse("matches")).data["count"], 0)

    def test_history_paginates_ten_profiles(self):
        self.sign_in(self.alex)
        for i in range(11):
            other = make_profile(f"viewed{i}@example.test")
            self.assertEqual(self.client.get(reverse("profile", args=[other.pk])).status_code, 200)
        first = self.client.get(reverse("viewed"))
        second = self.client.get(reverse("viewed"), {"page": 2})
        self.assertEqual(first.data["count"], 11)
        self.assertEqual(len(first.data["results"]), 10)
        self.assertEqual(len(second.data["results"]), 1)

    def test_contact_requires_mutual_like_visibility_and_both_consents(self):
        url = reverse("contact", args=[self.ana.pk])
        self.sign_in(self.alex)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.create_match()
        self.sign_in(self.alex)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.patch(reverse("me"), {"share_contact": True}, format="json").status_code, 400)
        self.client.patch(reverse("me"), {"contact": "@alex", "share_contact": True}, format="json")
        self.sign_in(self.ana)
        self.client.patch(reverse("me"), {"contact": "@ana", "share_contact": True}, format="json")
        self.sign_in(self.alex)
        response = self.client.get(url)
        self.assertEqual(response.data, {"profile_id": self.ana.pk, "contact": "@ana"})
        self.assertIn("no-store", response.headers["Cache-Control"])

        self.sign_in(self.ana)
        self.client.patch(reverse("me"), {"is_visible": False}, format="json")
        self.sign_in(self.alex)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.get(reverse("profile", args=[self.ana.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("matches")).data["count"], 0)

    def test_invitation_requires_match_and_can_only_be_answered_by_recipient(self):
        listing = reverse("invitation-list")
        data = {"recipient_id": self.ana.pk, "message": "Встретимся в субботу?"}
        self.sign_in(self.alex)
        self.assertEqual(self.client.post(listing, data, format="json").status_code, 403)
        self.create_match()
        self.sign_in(self.alex)
        created = self.client.post(listing, data, format="json")
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.data["status"], "pending")
        detail = reverse("invitation-detail", args=[created.data["id"]])
        self.assertEqual(self.client.post(listing, data, format="json").status_code, 400)
        self.assertEqual(self.client.patch(detail, {"status": "accepted"}, format="json").status_code, 403)

        self.sign_in(self.ivan)
        self.assertEqual(self.client.get(detail).status_code, 404)
        self.sign_in(self.ana)
        self.assertEqual(self.client.get(listing).data["count"], 1)
        self.assertEqual(self.client.post(listing, {
            "recipient_id": self.alex.pk, "message": "Хорошо",
        }, format="json").status_code, 400)
        self.assertEqual(self.client.patch(detail, {"status": "accepted"}, format="json").status_code, 200)
        self.assertEqual(self.client.patch(detail, {"status": "declined"}, format="json").status_code, 400)
        self.assertEqual(Invitation.objects.get().status, Invitation.Status.ACCEPTED)

        self.react(self.alex, self.ana, "dislike")
        self.assertEqual(self.client.get(detail).status_code, 404)

    def test_photos_are_validated_and_follow_profile_privacy(self):
        with TemporaryDirectory() as directory, override_settings(MEDIA_ROOT=directory):
            self.sign_in(self.ana)
            path = reverse("photo-list")
            invalid = SimpleUploadedFile("bad.png", b"not a picture", content_type="image/png")
            self.assertEqual(self.client.post(path, {"image": invalid}, format="multipart").status_code, 400)

            def upload():
                pixels = BytesIO()
                Image.new("RGB", (4, 4), "red").save(pixels, format="PNG")
                image = SimpleUploadedFile("profile.png", pixels.getvalue(), content_type="image/png")
                response = self.client.post(path, {"image": image}, format="multipart")
                self.assertEqual(response.status_code, 201)
                return response.data

            first = upload()
            second = upload()
            self.assertTrue(first["is_primary"])
            self.assertFalse(second["is_primary"])
            second_pk = second["id"]
            self.assertEqual(self.client.put(reverse("photo-primary", args=[second_pk])).status_code, 200)
            self.assertEqual(self.client.get(reverse("me")).data["primary_photo"]["id"], second_pk)
            content = reverse("photo-content", args=[second_pk])
            self.sign_in(self.alex)
            visible = self.client.get(content)
            self.assertEqual(visible.status_code, 200)
            self.assertEqual(visible.headers["Content-Type"], "image/png")
            visible.close()
            self.assertEqual(self.client.delete(reverse("photo-delete", args=[second_pk])).status_code, 404)

            self.sign_in(self.ana)
            self.client.patch(reverse("me"), {"is_visible": False}, format="json")
            self.sign_in(self.alex)
            self.assertEqual(self.client.get(content).status_code, 404)
            self.sign_in(self.ana)
            owned_file = self.client.get(content)
            self.assertEqual(owned_file.status_code, 200)
            owned_file.close()

            stored = Path(Photo.objects.get(pk=second_pk).image.path)
            self.assertTrue(stored.is_file())
            with self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(self.client.delete(reverse("photo-delete", args=[second_pk])).status_code, 204)
            self.assertFalse(stored.exists())
            self.assertEqual(self.client.get(reverse("me")).data["primary_photo"]["id"], first["id"])

    def test_swagger_and_openapi_are_available(self):
        self.assertEqual(self.client.get(reverse("swagger")).status_code, 200)
        schema = self.client.get(reverse("schema"), HTTP_ACCEPT="application/vnd.oai.openapi+json")
        self.assertEqual(schema.status_code, 200)
        paths = schema.json()["paths"]
        for path, method in (
            ("/api/auth/register/", "post"),
            ("/api/profiles/discover/", "get"),
            ("/api/profiles/{id}/reaction/", "put"),
            ("/api/invitations/{id}/", "patch"),
        ):
            self.assertIn(method, paths[path])
