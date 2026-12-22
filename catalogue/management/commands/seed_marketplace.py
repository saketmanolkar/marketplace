"""Populate a development catalogue without resetting existing shop data."""
import os
import secrets
from collections import Counter
from datetime import timedelta
from itertools import combinations
from pathlib import Path
from zoneinfo import ZoneInfo

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files import File
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from auctions.models import Auction, AuctionStatus
from catalogue.models import Category, Product, ProductUnit
from catalogue.seed_data import CATEGORY_TOTALS, DEMO_ENDS, PRODUCTS, TYPE_TOTALS
from catalogue.services import save_product_with_stock

ASSETS = Path(__file__).resolve().parents[2] / "seed_images"
IST = ZoneInfo("Asia/Kolkata")


def missing_listings(existing):
    """Prefer exact category and format gaps, then fill remaining slots by category."""
    slots = sum(CATEGORY_TOTALS.values()) - len(existing)
    names = {p.name.strip().casefold() for p in existing}
    keys = {p.image.name.split("/")[2] for p in existing
            if p.image and p.image.name.startswith("products/seed/")}
    categories = Counter(p.category.name for p in existing)
    kinds = Counter(p.listing_type for p in existing)
    pool = [row for row in PRODUCTS if row.key not in keys and row.name.casefold() not in names]
    while slots > 0 and pool:
        # Rows within each category are ordered to complement the original six listings.
        row = min(pool, key=lambda r: (
            categories[r.category] >= CATEGORY_TOTALS[r.category],
            kinds[r.kind] >= TYPE_TOTALS[r.kind],
        ))
        pool.remove(row)
        yield row
        categories[row.category] += 1
        kinds[row.kind] += 1
        slots -= 1


def ensure_accounts():
    users = get_user_model().objects
    active = [u for u in users.filter(is_active=True).order_by("pk") if u.has_usable_password()]
    admins = [u for u in active if u.is_staff and u.is_superuser]
    buyers = [u for u in active if not u.is_staff and not u.is_superuser]
    credentials = []
    for group, target, label in ((admins, 1, "admin"), (buyers, 2, "buyer")):
        while len(group) < target:
            number = len(group) + 1
            email = f"demo-{label}{number}@example.test"
            if users.filter(email__iexact=email).exists():
                raise CommandError(f"{email} already exists with an incompatible role or login. No changes saved.")
            configured = os.getenv(f"SEED_{label.upper()}{number}_PASSWORD")
            password = configured or secrets.token_urlsafe(18)
            create = users.create_superuser if label == "admin" else users.create_user
            group.append(create(email=email, password=password, first_name="Demo",
                                last_name=f"{label.title()} {number}"))
            credentials.append(f"{email}  " + ("password from environment" if configured else password))
    return len(admins), len(buyers), credentials


def add_listing(row, category, now, written):
    terms = row.terms
    auction = None
    if terms:
        if row.price is not None and row.price <= max(terms.start, terms.reserve):
            raise CommandError(f"{row.key}: Buy Now must exceed both auction prices.")
        start = now + timedelta(hours=2)
        auction = Auction(starting_price=terms.start, reserve_price=terms.reserve,
                          minimum_increment=terms.increment, current_price=terms.start,
                          start_time=start, end_time=start + timedelta(minutes=terms.minutes))
    asset = ASSETS / f"{row.key}.webp"
    if not asset.is_file():
        raise CommandError(f"Missing photograph: {asset}")
    # Reserve the bundled file name during validation. The final storage path includes
    # both generated IDs, so demo mode cannot mistake a later round for the seeded one.
    product = Product(name=row.name, category=category, description=row.description,
                      specifications=row.specs, tags=row.tags, listing_type=row.kind,
                      price=row.price, image=asset.name)
    save_product_with_stock(product, row.quantity, auction=auction)
    filename = f"seed/{row.key}/{product.pk}-{auction.pk if auction else 0}/photo.webp"
    with asset.open("rb") as source:
        product.image.save(filename, File(source), save=False)
    written.append((product.image.storage, product.image.name))
    product.save(update_fields=["image"])


def schedule_demo(now):
    """Prefer the original trio, then other untouched seed rounds of both formats."""
    rows = {row.key: row for row in PRODUCTS if row.terms}
    opening = now + timedelta(seconds=30)
    deadline = now + timedelta(minutes=10)
    candidates = []
    products = Product.objects.select_for_update().filter(image__startswith="products/seed/").order_by("pk")
    for product in products:
        key = product.image.name.split("/")[2]
        row = rows.get(key)
        if not row or product.listing_type != row.kind:
            continue
        units = list(product.units.select_for_update())
        if len(units) != 1 or units[0].sold or units[0].order_items.exists():
            continue
        rounds = list(units[0].auctions.select_for_update())
        if len(rounds) != 1:
            continue
        auction = rounds[0]
        expected = f"products/seed/{row.key}/{product.pk}-{auction.pk}/"
        if not product.image.name.startswith(expected):
            continue
        if auction.winner_id or auction.bids.exists() or auction.order_items.exists():
            continue
        if not auction.can_edit_times:
            continue
        # Reuse a demo already in progress, including a previously selected substitute.
        ready = auction.start_time <= opening and now < auction.end_time <= deadline
        candidates.append((row, product, auction, ready))

    candidates.sort(key=lambda item: (not item[3], DEMO_ENDS.get(item[0].key, 10)))
    trio = next((group for group in combinations(candidates, 3)
                 if len({row.kind for row, *_ in group}) == 2), None)
    if not trio:
        raise CommandError(
            f"Demo needs three editable seeded auctions covering both formats. Found {len(candidates)} "
            "eligible rounds. Closed, modified, sold or previously bid-on rounds cannot be used."
        )
    for minutes, (_, product, auction, ready) in zip(sorted(DEMO_ENDS.values()), trio):
        if not ready:
            auction.start_time = opening
            auction.end_time = now + timedelta(minutes=minutes)
            save_product_with_stock(product, 0, auction=auction)
    return [auction.pk for _, _, auction, _ in trio]


class Command(BaseCommand):
    help = "Top up to 30 instruments and ensure one admin and two buyers. Development only."

    def add_arguments(self, parser):
        parser.add_argument("--demo", action="store_true",
                            help="Start three safe seed auctions in 30 seconds, ending in 5, 7 and 9 minutes.")

    def handle(self, *args, **options):
        # Only the local Compose backend opts into seeding with debug disabled.
        if not settings.DEBUG and os.getenv("DJANGO_ALLOW_DEMO_SEED") != "1":
            raise CommandError("Demo seeding is disabled in this environment.")
        now = timezone.now().replace(microsecond=0)
        written = []
        demo_ids = []
        try:
            with transaction.atomic():
                # Concurrent seed commands serialize on the four existing category rows.
                categories = {c.name: c for c in Category.objects.select_for_update().order_by("pk")}
                if set(categories) != set(CATEGORY_TOTALS):
                    raise CommandError("Apply the catalogue category migration first.")
                existing = list(Product.objects.select_related("category"))
                initial_units = ProductUnit.objects.count()
                initial_rounds = Auction.objects.count()
                admins, buyers, credentials = ensure_accounts()
                for row in missing_listings(existing):
                    add_listing(row, categories[row.category], now, written)
                if options["demo"]:
                    demo_ids = schedule_demo(now)
        except Exception:
            # File storage is outside the SQL transaction. Never remove pre-existing files.
            for storage, name in written:
                storage.delete(name)
            raise

        for credential in credentials:
            self.stdout.write(f"New development login: {credential}")
        self.stdout.write(f"Accounts: {admins} admin, {buyers} buyers ({len(credentials)} created)")
        products = list(Product.objects.select_related("category"))
        photos = sum(1 for p in products if p.image and p.image.storage.exists(p.image.name))
        self.stdout.write(f"Products: {len(products)} ({len(existing)} existing, {len(written)} added), "
                          f"images: {photos}, units: {ProductUnit.objects.count()} ({initial_units} existing)")
        for counts, target in ((Counter(p.category.name for p in products), CATEGORY_TOTALS),
                               (Counter(p.listing_type for p in products), TYPE_TOTALS)):
            self.stdout.write("  ".join(f"{name.value}={counts[name]}" for name in target))
            if counts != target:
                self.stderr.write("Distribution differs from target. Existing data was preserved.")
        scheduled = Auction.objects.filter(status=AuctionStatus.SCHEDULED).order_by("end_time")
        self.stdout.write(f"Auctions: {Auction.objects.count()} ({initial_rounds} existing), "
                          f"scheduled: {scheduled.count()} (IST)")
        display = scheduled
        if demo_ids:
            self.stdout.write("Live demo — three auctions ending within 10 minutes (IST, before bid extensions)")
            display = Auction.objects.filter(pk__in=demo_ids).order_by("end_time")
        for a in display.select_related("product_unit__product"):
            self.stdout.write(f"{a.product_unit.product.name}: {a.start_time.astimezone(IST):%d %b %H:%M:%S}"
                              f" – {a.end_time.astimezone(IST):%d %b %H:%M:%S}")
