from django import forms
from django.forms import formset_factory, inlineformset_factory
from django.urls import reverse
from django.utils.html import format_html

from .models import (
    Location, Partner, ProcessStage, Product, ProductionBatch,
    StockMovement, Transfer, TransferLine, User, Variant,
)


class VariantSearchWidget(forms.Widget):
    """A search box that fills a hidden field with the chosen variant's id."""

    def render(self, name, value, attrs=None, renderer=None):
        label = ""
        if value and str(value).isdigit():
            variant = Variant.objects.select_related("product").filter(pk=value).first()
            label = str(variant) if variant else ""
        return format_html(
            '<div class="variant-search position-relative" data-url="{}">'
            '<input type="text" class="form-control" placeholder="Search by name, colour or SKU" '
            'autocomplete="off" value="{}">'
            '<input type="hidden" name="{}" value="{}">'
            '<div class="variant-results list-group position-absolute w-100 shadow d-none" '
            'style="z-index: 1050;"></div>'
            '</div>',
            reverse("variant_search"), label, name, value or "",
        )


class BootstrapMixin:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            is_select = isinstance(field.widget, forms.Select)
            field.widget.attrs["class"] = "form-select" if is_select else "form-control"


# ---------- products ----------

class ProductForm(forms.ModelForm):
    class Meta:
        model = Product
        fields = ["name", "category", "standard_wholesale_price", "identifier"]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "category": forms.TextInput(attrs={"class": "form-control"}),
            "standard_wholesale_price": forms.NumberInput(attrs={"class": "form-control", "step": "0.01"}),
            "identifier": forms.TextInput(attrs={"class": "form-control"}),
        }


VariantFormSet = inlineformset_factory(
    Product, Variant, fields=["colour", "sku"], extra=1, can_delete=False,
    widgets={
        "colour": forms.TextInput(attrs={"class": "form-control"}),
        "sku": forms.TextInput(attrs={"class": "form-control"}),
    },
)


# ---------- sale / receive / adjust: a header plus rows of items ----------

class LineForm(BootstrapMixin, forms.Form):
    variant = forms.ModelChoiceField(
        queryset=Variant.objects.select_related("product"), widget=VariantSearchWidget)
    quantity = forms.IntegerField(min_value=1)


LineFormSet = formset_factory(LineForm, extra=0, min_num=1, validate_min=True)


class SaleHeaderForm(BootstrapMixin, forms.Form):
    location = forms.ModelChoiceField(
        queryset=Location.objects.filter(is_transit=False), label="Sold from")
    reference = forms.CharField(max_length=100, required=False)


class ReceiveHeaderForm(BootstrapMixin, forms.Form):
    location = forms.ModelChoiceField(
        queryset=Location.objects.filter(is_transit=False), label="Received into")
    reference = forms.CharField(
        max_length=100, required=False,
        help_text="Optional, e.g. a delivery note or order number.")


class AdjustHeaderForm(BootstrapMixin, forms.Form):
    DIRECTIONS = [("ADD", "Add stock (found, correction)"), ("REMOVE", "Remove stock (damage, loss)")]

    location = forms.ModelChoiceField(
        queryset=Location.objects.filter(is_transit=False),
        help_text="Where the stock is being added or removed.")
    direction = forms.ChoiceField(choices=DIRECTIONS)
    reason = forms.CharField(max_length=100)


# ---------- transfers ----------

class TransferHeaderForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Transfer
        fields = ["from_location", "to_location", "note"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        places = Location.objects.filter(is_transit=False)
        self.fields["from_location"].queryset = places
        self.fields["to_location"].queryset = places

    def clean(self):
        data = super().clean()
        if data.get("from_location") and data.get("from_location") == data.get("to_location"):
            raise forms.ValidationError("Choose two different locations.")
        return data


class TransferLineForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = TransferLine
        fields = ["variant", "quantity"]
        widgets = {"variant": VariantSearchWidget}

    def clean_quantity(self):
        qty = self.cleaned_data["quantity"]
        if qty < 1:
            raise forms.ValidationError("Quantity must be at least 1.")
        return qty


TransferLineFormSet = inlineformset_factory(
    Transfer, TransferLine, form=TransferLineForm,
    extra=0, min_num=1, validate_min=True, can_delete=False,
)


# ---------- movement history filter ----------

class MovementFilterForm(BootstrapMixin, forms.Form):
    variant = forms.ModelChoiceField(
        queryset=Variant.objects.select_related("product"), required=False,
        widget=VariantSearchWidget)
    location = forms.ModelChoiceField(
        queryset=Location.objects.all(), required=False, empty_label="All locations")
    type = forms.ChoiceField(
        choices=[("", "All types")] + StockMovement.Type.choices, required=False)
    user = forms.ModelChoiceField(
        queryset=User.objects.all(), required=False, empty_label="All users")
    date_from = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    date_to = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))


# ---------- production ----------

class BatchForm(BootstrapMixin, forms.ModelForm):
    planned_quantity = forms.IntegerField(min_value=1, label="Pieces to make")

    class Meta:
        model = ProductionBatch
        fields = ["variant", "planned_quantity", "cloth_used", "output_location", "note"]
        widgets = {"variant": VariantSearchWidget}
        labels = {
            "variant": "Making (final colour)",
            "cloth_used": "Cloth used (metres)",
            "output_location": "Finished goods go to",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["output_location"].queryset = Location.objects.filter(is_transit=False)


class StepForm(BootstrapMixin, forms.Form):
    stage = forms.ModelChoiceField(queryset=ProcessStage.objects.all())
    partner = forms.ModelChoiceField(queryset=Partner.objects.all(), required=False, empty_label="In house")


StepFormSet = formset_factory(StepForm, extra=0, min_num=1, validate_min=True, can_delete=True)