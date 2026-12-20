from django import forms
from django.core.exceptions import ValidationError

from .models import ListingType, Product
from .services import stock_limit, validate_stock


class StockQuantityField(forms.IntegerField):
    def to_python(self, value):
        # Django normally accepts "2.0". Stock entries must use whole-number notation.
        if value not in self.empty_values and not str(value).strip().isdecimal():
            raise ValidationError(self.error_messages["invalid"], code="invalid")
        return super().to_python(value)


class ProductAdminForm(forms.ModelForm):
    initial_quantity = StockQuantityField(
        min_value=1, max_value=stock_limit(), initial=1,
        help_text="Number of unsold units to create. Auctions always start with one.",
    )
    add_stock = StockQuantityField(
        min_value=0, max_value=stock_limit(), initial=0, required=False,
        help_text="Append unsold units. Leave blank or enter 0 for no change.",
    )

    class Meta:
        model = Product
        fields = "__all__"

    class Media:
        js = ("catalogue/admin_inventory.js",)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance._state.adding:
            self.fields.pop("add_stock")
            # Disabled inputs are omitted by browsers. Default an omitted quantity to one.
            if self.is_bound and "initial_quantity" not in self.data:
                self.data = self.data.copy()
                self.data["initial_quantity"] = "1"
        else:
            self.fields.pop("initial_quantity")
            if self.instance.listing_type != ListingType.FIXED_PRICE or (
                self._meta.fields is not None and "add_stock" not in self._meta.fields
            ):
                self.fields.pop("add_stock")

    def clean(self):
        data = super().clean()
        creating = self.instance._state.adding
        for key in ("initial_quantity", "add_stock"):
            if key in self.data and key not in self.fields:
                raise ValidationError("This inventory input is unavailable for this listing.")

        field = "initial_quantity" if creating else "add_stock"
        if field in self.errors or "listing_type" not in data:
            return data

        quantity = data.get(field) or 0
        current = None if creating else self.instance
        try:
            validate_stock(quantity, data["listing_type"], current)
        except ValidationError as error:
            self.add_error(field if quantity else "listing_type", error)
        else:
            self.units_to_create = quantity
        return data
