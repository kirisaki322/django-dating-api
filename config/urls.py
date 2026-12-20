from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from rest_framework.routers import SimpleRouter

from dating import views
from dating.models import Reaction

router = SimpleRouter()
router.register("invitations", views.InvitationViewSet, basename="invitation")

urlpatterns = [
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger"),
    path("api/auth/register/", views.RegisterView.as_view(), name="register"),
    path("api/auth/token/", views.LoginView.as_view(), name="token"),
    path("api/auth/token/refresh/", views.RefreshView.as_view(), name="token-refresh"),
    path("api/me/", views.OwnerProfileView.as_view(), name="me"),
    path("api/me/photos/", views.PhotoListView.as_view(), name="photo-list"),
    path("api/me/photos/<int:pk>/", views.PhotoDeleteView.as_view(), name="photo-delete"),
    path("api/me/photos/<int:pk>/primary/", views.PrimaryPhotoView.as_view(), name="photo-primary"),
    path("api/photos/<int:pk>/content/", views.PhotoContentView.as_view(), name="photo-content"),
    path("api/profiles/discover/", views.DiscoverView.as_view(), name="discover"),
    path("api/profiles/<int:pk>/", views.ProfileDetailView.as_view(), name="profile"),
    path("api/profiles/<int:pk>/reaction/", views.ReactionView.as_view(), name="reaction"),
    path("api/profiles/<int:pk>/contact/", views.ContactView.as_view(), name="contact"),
    path("api/me/matches/", views.MatchesView.as_view(), name="matches"),
    path("api/me/history/viewed/", views.ProfileHistoryView.as_view(history_type="viewed"), name="viewed"),
    path("api/me/history/liked/", views.ProfileHistoryView.as_view(history_type=Reaction.Kind.LIKE), name="liked"),
    path("api/me/history/disliked/", views.ProfileHistoryView.as_view(history_type=Reaction.Kind.DISLIKE), name="disliked"),
    path("api/me/history/received/", views.ProfileHistoryView.as_view(history_type="received"), name="received"),
    path("api/", include(router.urls)),
]
