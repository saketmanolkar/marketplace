# Django forms parse the submitted fields before the stock service writes anything.
from django import forms
# PermissionDenied blocks unauthorized changes. ValidationError lets staff correct input.
from django.core.exceptions import PermissionDenied, ValidationError

# Use the auction model for field precision and the shared list of editable terms.
from auctions.models import CONFIG_FIELDS, TIME_FIELDS, Auction, AuctionStatus

# Apply the same stock limits and listing rules in the admin and the service.
from .models import AUCTION_TYPES, ListingType, Product
from .services import stock_limit, validate_stock


class StockQuantityField(forms.IntegerField):
    def to_python(self, value):
        # Django normally accepts "2.0". Stock entries must use whole-number notation.
        if value not in self.empty_values and not str(value).strip().isdecimal():
            raise ValidationError(self.error_messages["invalid"], code="invalid")
        return super().to_python(value)


def auction_time(*, required=False):
    # Django interprets the browser's local date and time in the active Django timezone.
    return forms.DateTimeField(
        required=required,
        widget=forms.DateTimeInput(
            format="%Y-%m-%dT%H:%M:%S", attrs={"type": "datetime-local", "step": 1}
        ),
        help_text="India Standard Time (IST, UTC+05:30). New schedules must start in the future.",
    )


class ScheduleForm(forms.Form):
    start_time = auction_time(required=True)
    end_time = auction_time(required=True)


class ProductAdminForm(forms.ModelForm):
    # Auction terms go to the Auction table. Stock inputs determine how many units to create.
    starting_price = Auction._meta.get_field("starting_price").formfield(required=False)
    reserve_price = Auction._meta.get_field("reserve_price").formfield(required=False)
    minimum_increment = Auction._meta.get_field("minimum_increment").formfield(required=False)
    start_time = auction_time()
    end_time = auction_time()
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
        help_texts = {"tags": 'Enter up to 8 tags as a JSON list, e.g. ["Acoustic", "Beginner"].'}
        widgets = {"tags": forms.Textarea(attrs={"rows": 2})}

    def clean_tags(self):
        """A blank optional form field represents an empty list."""
        if self.data.get("tags", "") == "":
            return []
        return self.cleaned_data["tags"]

    # Load the inventory controls only on pages that render this form.
    class Media:
        js = ("catalogue/admin_inventory.js",)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.auction = None
        self.existing = None
        # Explicitly declared form fields survive Django admin's fieldset filtering.
        self.can_configure = self._meta.fields is None or "reserve_price" in self._meta.fields
        if not self.can_configure:
            for field in CONFIG_FIELDS:
                self.fields.pop(field, None)
            if "listing_type" in self.fields:
                if self.instance.listing_type in AUCTION_TYPES:
                    self.fields["listing_type"].disabled = True
                    self.fields["price"].disabled = True
                else:
                    self.fields["listing_type"].choices = [
                        (ListingType.FIXED_PRICE, ListingType.FIXED_PRICE.label)
                    ]
        if self.instance._state.adding:
            self.fields.pop("add_stock")
            # Disabled inputs are omitted by browsers. Default an omitted quantity to one.
            if self.is_bound and "initial_quantity" not in self.data:
                self.data = self.data.copy()
                self.data["initial_quantity"] = "1"
        else:
            if self.can_configure and self.instance.listing_type in AUCTION_TYPES:
                self.existing = self.instance.ongoing_auction()
                if self.existing:
                    edit_times = self.existing.can_edit_times
                    for field in CONFIG_FIELDS:
                        self.initial[field] = getattr(self.existing, field)
                        editable = edit_times if field in TIME_FIELDS else self.existing.configurable
                        self.fields[field].disabled = not editable
                else:
                    # Let staff edit the product without scheduling another round.
                    self.fields["starting_price"].widget.attrs["data-optional-round"] = "true"
                    self.fields["starting_price"].help_text = (
                        "Leave all auction fields blank to keep the previous round closed."
                    )
            self.fields.pop("initial_quantity")
            if self.instance.listing_type != ListingType.FIXED_PRICE or (
                self._meta.fields is not None and "add_stock" not in self._meta.fields
            ):
                self.fields.pop("add_stock")

    def clean_auction(self, data):
        kind = data.get("listing_type")
        if kind not in AUCTION_TYPES:
            if any(data.get(field) is not None for field in CONFIG_FIELDS):
                raise ValidationError("Fixed-price products cannot have auction terms.")
            return
        if kind == ListingType.AUCTION:
            data["price"] = None
        if self.existing:
            if any(self.fields[field].disabled and field in self.data for field in CONFIG_FIELDS):
                raise ValidationError("This auction is locked.")

        # A completed auction stays in history. Only start another round on explicit input.
        if not self.instance._state.adding and self.instance.listing_type in AUCTION_TYPES:
            if self.existing and not any(field in self.data for field in CONFIG_FIELDS):
                return
            if not self.existing and not any(data.get(field) is not None for field in CONFIG_FIELDS):
                return
        for field in CONFIG_FIELDS:
            if data.get(field) is None and field not in self.errors:
                self.add_error(field, "This field is required for an auction.")
        if any(field in self.errors for field in CONFIG_FIELDS):
            return
        if not self.instance._state.adding and self.instance.units.filter(sold=True).exists():
            raise ValidationError("A sold instrument cannot be auctioned.")

        auction = self.existing or Auction()
        if self.existing and not any(field in self.changed_data for field in CONFIG_FIELDS):
            return
        for field in CONFIG_FIELDS:
            setattr(auction, field, data[field])
        if self.existing and "start_time" in self.changed_data:
            auction.status = AuctionStatus.SCHEDULED
        auction.current_price = auction.starting_price
        # A new product has no unit yet. The service validates the relationship after saving it.
        try:
            auction.full_clean(exclude=["product_unit"], validate_constraints=False)
        except ValidationError as error:
            for field, messages in error.message_dict.items():
                self.add_error(field if field in CONFIG_FIELDS else None, messages)
        else:
            self.auction = auction

    def clean(self):
        data = super().clean()
        creating = self.instance._state.adding
        # Check submitted keys too. A crafted request can include fields hidden by the form.
        if not self.can_configure:
            if any(field in self.data for field in CONFIG_FIELDS):
                raise PermissionDenied
            if self.data.get("listing_type", self.instance.listing_type) != self.instance.listing_type:
                raise PermissionDenied
        for key in ("initial_quantity", "add_stock"):
            if key in self.data and key not in self.fields:
                raise ValidationError("This inventory input is unavailable for this listing.")

        field = "initial_quantity" if creating else "add_stock"
        if "listing_type" not in data:
            return data
        if field not in self.errors:
            quantity = data.get(field) or 0
            current = None if creating else self.instance
            try:
                validate_stock(quantity, data["listing_type"], current)
            except ValidationError as error:
                self.add_error(field if quantity else "listing_type", error)
            else:
                # Pass the validated number of new units to ProductAdmin.save_model.
                self.units_to_create = quantity
        if self.can_configure:
            self.clean_auction(data)
        return data
