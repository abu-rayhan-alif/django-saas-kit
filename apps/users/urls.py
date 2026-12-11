from django.urls import path

from apps.users.views import MeView, ProfileView, UserCreateView, UserDataExportView, UserListView

urlpatterns = [
    path("", UserListView.as_view(), name="user-list"),
    path("list/", UserListView.as_view(), name="user-list-alt"),
    path("create/", UserCreateView.as_view(), name="user-create"),
    path("me/", MeView.as_view(), name="user-me"),
    path("me/export/", UserDataExportView.as_view(), name="user-me-export"),
    path("me/profile/", ProfileView.as_view(), name="user-profile"),
]
