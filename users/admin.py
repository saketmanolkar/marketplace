# Register the custom account with the admin site and reuse Django's password forms.
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

# Use the same email-based account model that authentication uses.
from .models import User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    ordering = ("email",)
    list_display = ("email", "first_name", "last_name", "username", "is_staff", "is_active")
    search_fields = ("email", "first_name", "last_name", "username")
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Personal info", {"fields": ("first_name", "last_name", "username")}),
        *BaseUserAdmin.fieldsets[2:],  # Keep permissions and important dates.
    )
    # New accounts need password confirmation. Existing accounts use the password change form.
    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": (
                    "email",
                    "first_name",
                    "last_name",
                    "username",
                    "usable_password",
                    "password1",
                    "password2",
                ),
            },
        ),
    )

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        if db_field.name == "username":
            # Django's UsernameField expects text. User.save() stores a blank as NULL.
            kwargs["empty_value"] = ""
        return super().formfield_for_dbfield(db_field, request, **kwargs)
