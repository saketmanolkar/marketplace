# Match the project's Python 3.13 environment. The pinned PostgreSQL driver
# includes its own client libraries, so no build tools or database server are needed.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app

# Reuse this layer when only application code changes.
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir --disable-pip-version-check -r requirements.txt

# Fresh named volumes inherit these writable directories from the image.
RUN groupadd --system marketplace \
    && useradd --system --gid marketplace --no-create-home marketplace \
    && mkdir -p /app/media /app/staticfiles /var/lib/marketplace \
    && chown marketplace:marketplace /app/media /app/staticfiles /var/lib/marketplace \
    && chmod 700 /var/lib/marketplace

# Some host migrations are owner-readable only. Grant the app group read
# access inside the image while keeping source files owned by root.
COPY --chown=root:marketplace . .
# Fail at build time if the build context omitted the seed command or photos.
RUN chmod -R g+rX /app \
    && test -f docker/initialize.py \
    && test -f catalogue/management/commands/seed_marketplace.py \
    && test "$(find catalogue/seed_images -name '*.webp' | wc -l)" -ge 30
USER marketplace
EXPOSE 8000
CMD ["sh", "docker/backend-start.sh"]
