from django.urls import path, include
from django.contrib import admin
from django.contrib.auth.views import LogoutView

from . import views

urlpatterns = [
    path("", views.index, name="index"),
    path("login/", views.StaffLoginView.as_view(), name="login"),
    path("logout/", LogoutView.as_view(next_page="login"), name="logout"),
    path("products/", views.products, name="products"),
    path("products/add/", views.add_product, name="add_product"),
    path("products/<int:product_id>/", views.product_detail, name="product_detail"),
    path("stock/", views.stock, name="stock"),
    path("receive/", views.receive, name="receive"),
    path("sale/", views.sale, name="sale"),
    path("adjust/", views.adjustment, name="adjustment"),
    path("transfer/", views.transfer, name="transfer"),
    path("history/", views.history, name="history"),
    path("production/", views.production, name="production"),
    path("production/new/", views.batch_new, name="production_new"),
    path("production/wip/", views.wip, name="production_wip"),
    path("production/<int:batch_id>/", views.batch_detail, name="production_detail"),
    path("production/<int:batch_id>/action/", views.batch_action, name="production_action"),
    path("api/variants/", views.variant_search, name="variant_search"),
]