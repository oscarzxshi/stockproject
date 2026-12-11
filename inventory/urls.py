from django.contrib.auth.views import LogoutView
from django.urls import path

from . import views

urlpatterns = [
    path("", views.index, name="index"),
    path("login/", views.StaffLoginView.as_view(), name="login"),
    path("logout/", LogoutView.as_view(next_page="login"), name="logout"),

    path("products/", views.products, name="products"),
    path("products/add/", views.add_product, name="add_product"),
    path("products/<int:product_id>/", views.product_detail, name="product_detail"),
    path("stock/", views.stock, name="stock"),
    path("history/", views.history, name="history"),

    path("sale/", views.sale, name="sale"),
    path("receive/", views.receive, name="receive"),
    path("adjust/", views.adjustment, name="adjustment"),

    path("transfers/", views.transfers, name="transfers"),
    path("transfers/new/", views.transfer_new, name="transfer_new"),
    path("transfers/<int:transfer_id>/", views.transfer_detail, name="transfer_detail"),
    path("transfers/<int:transfer_id>/status/", views.transfer_status, name="transfer_status"),

    path("production/", views.production, name="production"),
    path("production/new/", views.batch_new, name="production_new"),
    path("production/wip/", views.wip, name="production_wip"),
    path("production/<int:batch_id>/", views.batch_detail, name="production_detail"),
    path("production/<int:batch_id>/action/", views.batch_action, name="production_action"),

    path("api/variants/", views.variant_search, name="variant_search"),
]